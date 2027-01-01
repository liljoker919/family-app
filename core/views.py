import logging

from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView
from django.contrib.auth.views import PasswordChangeView as DjangoPasswordChangeView
from django.contrib.auth.views import PasswordResetConfirmView as DjangoPasswordResetConfirmView
from django.contrib import messages
from django.core.mail import send_mail
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.templatetags.static import static
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.views import View
from django.views.generic import RedirectView, TemplateView
from django_ratelimit.decorators import ratelimit
from invitations.forms import InviteForm
from invitations.utils import get_invitation_model

from .dashboard_data import build_dashboard_context
from .history import purge_account_history
from .data_export import build_export_zip
from .email_verification import email_verification_token, send_verification_email
from .forms import (
    AccountDeleteConfirmForm,
    AvatarForm,
    InvitedSignupForm,
    PasswordChangeForm,
    ProfileForm,
    SignupForm,
    WeeklyDigestForm,
)
from .invitations_adapter import user_signed_up
from .models import EmailVerification, FamilyAccount, FamilyMembership

Invitation = get_invitation_model()

logger = logging.getLogger(__name__)
User = get_user_model()


@method_decorator(ratelimit(key="ip", rate="5/m", method="POST", block=True), name="dispatch")
class RateLimitedLoginView(LoginView):
    def get_default_redirect_url(self):
        """#408 — a student-role user lands on their own agenda instead of
        the parent LOGIN_REDIRECT_URL everyone else gets. Queried fresh
        rather than via request.membership_role: login() runs inside
        form_valid() *after* TenantMiddleware already resolved that for the
        pre-login anonymous request, so it would still reflect the old,
        unauthenticated state here."""
        membership = FamilyMembership.objects.filter(user=self.request.user).only("role").first()
        if membership and membership.role == "student":
            return reverse("school:my_agenda")
        return super().get_default_redirect_url()


class UpgradeRequiredView(LoginRequiredMixin, TemplateView):
    template_name = "core/upgrade_required.html"


class UpgradeToFamilyView(LoginRequiredMixin, View):
    """Starts a Family-plan Stripe Checkout for an existing account. The
    only other place this was ever offered was OnboardingPlanView, which
    deliberately redirects away once onboarding_complete is True — meaning
    an account that picked Free at signup previously had no way to ever
    upgrade later. Linked from the Upgrade Required wall and the profile
    page."""

    def post(self, request):
        account = request.account
        if not account:
            messages.error(request, "No active family account found.")
            return redirect("core:dashboard")

        checkout_url = _create_family_checkout_session(request, account)
        if checkout_url is None:
            messages.error(
                request,
                "The Family plan isn't available for checkout right now — please try again shortly.",
            )
            return redirect("core:upgrade_required")
        return redirect(checkout_url)


# ── Onboarding ────────────────────────────────────────────────────────────

class OnboardingRedirectView(View):
    """Bare /onboarding/ routes to wherever the visitor actually belongs."""

    def get(self, request):
        if not request.user.is_authenticated:
            return redirect("core:onboarding_signup")
        account = request.account
        if not account or account.onboarding_complete:
            return redirect("core:dashboard")
        return redirect("core:onboarding_invite")


@method_decorator(ratelimit(key="ip", rate="5/m", method="POST", block=True), name="dispatch")
class OnboardingSignupView(View):
    """Step 1: create the User + FamilyAccount + owner FamilyMembership.

    The only entry point in the app that creates an account at all — no
    other registration flow exists yet (#309).

    Also doubles as the landing page for invite links (#310): django-invitations
    redirects here (INVITATIONS_SIGNUP_REDIRECT) after stashing a verified
    email in the session, so this branches into a simpler "join" form with no
    family_name field — they're joining an existing account, not creating one.
    """

    template_name = "core/onboarding_signup.html"
    invited_template_name = "core/onboarding_signup_invited.html"

    def get(self, request):
        if request.user.is_authenticated:
            return redirect("core:onboarding")
        # Carries "Subscribe" intent from the landing page's Family card
        # (#388 fallout) through signup + the invite step, so OnboardingPlanView
        # can skip straight to Stripe Checkout instead of asking again.
        if request.GET.get("plan") == "family":
            request.session["intended_plan"] = "family"
        invited_email = request.session.get("account_verified_email")
        if invited_email:
            return render(request, self.invited_template_name, {"form": InvitedSignupForm(), "email": invited_email})
        return render(request, self.template_name, {"form": SignupForm()})

    def post(self, request):
        if request.user.is_authenticated:
            return redirect("core:onboarding")
        invited_email = request.session.get("account_verified_email")
        if invited_email:
            return self._post_invited(request, invited_email)
        return self._post_fresh(request)

    def _post_fresh(self, request):
        form = SignupForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})

        data = form.cleaned_data
        user = User.objects.create_user(
            username=data["username"], email=data["email"], password=data["password1"],
        )
        account = FamilyAccount.objects.create(
            name=data["family_name"],
            slug=FamilyAccount.generate_unique_slug(data["family_name"]),
            owner=user,
        )
        FamilyMembership.objects.create(account=account, user=user, role="owner")

        # login() must run before the token is generated: Django's token
        # hash includes last_login, which login() updates via the
        # user_logged_in signal — generating the token first would bake in
        # a stale last_login that check_token() would then have never seen.
        login(request, user)

        EmailVerification.objects.create(user=user)
        send_verification_email(request, user)

        return redirect("core:onboarding_invite")

    def _post_invited(self, request, invited_email):
        form = InvitedSignupForm(request.POST)
        if not form.is_valid():
            return render(request, self.invited_template_name, {"form": form, "email": invited_email})

        if User.objects.filter(email__iexact=invited_email).exists():
            # Shouldn't normally happen (InviteForm blocks inviting an email
            # that's already a registered user), but don't 500 on the race.
            messages.error(request, "An account with that email already exists — sign in instead.")
            return redirect("login")

        data = form.cleaned_data
        user = User.objects.create_user(
            username=data["username"], email=invited_email, password=data["password1"],
        )

        # Fires invitations' accept_invite_after_signup handler (connected via
        # our custom adapter, see core/invitations_adapter.py), which marks
        # the Invitation accepted and fires invite_accepted — handled in
        # core/invitation_handlers.py to create the FamilyMembership.
        user_signed_up.send(sender=User, request=request, user=user)
        request.session.pop("account_verified_email", None)

        login(request, user)
        messages.success(request, "Welcome! You've joined the family.")
        return redirect("core:dashboard")


class OnboardingInviteView(LoginRequiredMixin, TemplateView):
    """Step 2: real invite form (#310), posts to SendInviteView."""

    template_name = "core/onboarding_invite.html"

    def get(self, request, *args, **kwargs):
        if not request.account:
            return redirect("core:dashboard")
        if request.account.onboarding_complete:
            return redirect("core:dashboard")
        return super().get(request, *args, **kwargs)


def _pending_invites_for(account):
    member_user_ids = FamilyMembership.objects.filter(account=account).values("user")
    return Invitation.objects.all_valid().filter(inviter__in=member_user_ids)


class SendInviteView(LoginRequiredMixin, View):
    """Rate-limited, Free-tier-capped wrapper around django-invitations'
    InviteForm — the only supported way to send an invite (#310). The
    package's own send-invite/send-json-invite URLs aren't wired at all
    (see family_project/urls.py)."""

    @method_decorator(ratelimit(key="ip", rate="5/m", method="POST", block=True))
    def dispatch(self, request, *args, **kwargs):
        return super().dispatch(request, *args, **kwargs)

    def post(self, request):
        account = request.account
        redirect_to = (
            "core:onboarding_invite" if account and not account.onboarding_complete else "core:invite_members"
        )

        if not account:
            messages.error(request, "No active family account found.")
            return redirect(redirect_to)

        if not account.has_family_access:
            member_count = FamilyMembership.objects.filter(account=account).count()
            pending_count = _pending_invites_for(account).count()
            if member_count + pending_count >= 2:
                messages.error(
                    request,
                    "The Free plan is capped at 2 members. Upgrade to Family for unlimited members.",
                )
                return redirect(redirect_to)

        form = InviteForm(request.POST)
        if not form.is_valid():
            error = next(iter(form.errors.get("email", [])), "Couldn't send that invite.")
            messages.error(request, error)
            return redirect(redirect_to)

        email = form.cleaned_data["email"]
        invite = form.save(email)
        invite.inviter = request.user
        invite.save()
        invite.send_invitation(request)
        messages.success(request, f"Invited {email}.")
        return redirect(redirect_to)


class InviteMembersView(LoginRequiredMixin, TemplateView):
    """Standalone "manage family members" page — unlike the onboarding invite
    step, this stays reachable after onboarding is complete."""

    template_name = "core/invite_members.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        account = self.request.account
        if account:
            context["members"] = FamilyMembership.objects.filter(account=account).select_related("user")
            context["pending_invites"] = _pending_invites_for(account)
        else:
            context["members"] = []
            context["pending_invites"] = []
        return context


def _create_family_checkout_session(request, account):
    """Returns a Stripe Checkout URL for the Family plan, or None if billing
    isn't configured yet (no Price ID / no API key) — mirrors the inert-until-
    configured pattern used everywhere else Stripe is touched (#307)."""

    price_id = getattr(settings, "STRIPE_FAMILY_PRICE_ID", "")
    if not price_id:
        logger.warning("Family plan checkout attempted with no STRIPE_FAMILY_PRICE_ID configured")
        return None

    live_mode = getattr(settings, "STRIPE_LIVE_MODE", False)
    secret_key = getattr(settings, "STRIPE_LIVE_SECRET_KEY", "") if live_mode else getattr(settings, "STRIPE_TEST_SECRET_KEY", "")
    if not secret_key:
        logger.warning("Family plan checkout attempted with no Stripe secret key configured")
        return None

    import stripe  # noqa: PLC0415
    from djstripe.models import Customer  # noqa: PLC0415

    stripe.api_key = secret_key
    customer, _created = Customer.get_or_create(subscriber=account)

    session = stripe.checkout.Session.create(
        mode="subscription",
        customer=customer.id,
        line_items=[{"price": price_id, "quantity": 1}],
        success_url=request.build_absolute_uri(reverse("core:onboarding_complete")),
        cancel_url=request.build_absolute_uri(reverse("core:onboarding_plan")),
    )
    return session.url


def _send_welcome_email(account):
    """#378 — fired once, only for a genuinely new account completing
    onboarding for the first time (never for invited members, who get their
    own "you've joined" messaging, and never for an existing account
    upgrading later — see the was_already_onboarded check in
    OnboardingCompleteView)."""
    try:
        send_mail(
            subject="Welcome to Hey Famly!",
            message=(
                f"Hi {account.owner.first_name or account.owner.username},\n\n"
                f"Your {account.name} account is ready to go.\n\n"
                "A few good first steps:\n"
                "- Add your first vehicle or property to start tracking maintenance\n"
                "- Add a task or two to your family's board\n"
                "- Invite the rest of your family so everyone's on the same page\n\n"
                "Jump in: https://heyfamlyapp.com/dashboard/\n\n"
                "— Hey Famly"
            ),
            from_email=None,
            recipient_list=[account.email],
        )
    except Exception:
        # A transient SES/network failure here must never break onboarding.
        logger.exception("Failed to send welcome email for account %s", account.pk)


def _create_billing_portal_session(request, account):
    """Returns a Stripe Billing Portal URL for managing/canceling the
    account's subscription, or None if unavailable (#357) — same
    inert-until-configured pattern as _create_family_checkout_session."""

    live_mode = getattr(settings, "STRIPE_LIVE_MODE", False)
    secret_key = getattr(settings, "STRIPE_LIVE_SECRET_KEY", "") if live_mode else getattr(settings, "STRIPE_TEST_SECRET_KEY", "")
    if not secret_key:
        logger.warning("Billing portal session attempted with no Stripe secret key configured")
        return None

    import stripe  # noqa: PLC0415
    from djstripe.models import Customer  # noqa: PLC0415

    stripe.api_key = secret_key
    customer = Customer.objects.filter(subscriber=account).first()
    if customer is None:
        logger.warning("Billing portal session attempted for account %s with no Stripe customer", account.pk)
        return None

    try:
        session = stripe.billing_portal.Session.create(
            customer=customer.id,
            return_url=request.build_absolute_uri(reverse("core:profile")),
        )
    except stripe.error.StripeError:
        # Most likely cause: the Customer Portal hasn't been configured in
        # the Stripe Dashboard yet (Settings -> Billing -> Customer portal)
        # — required once per Stripe account before this API works at all.
        logger.exception("Failed to create billing portal session for account %s", account.pk)
        return None
    return session.url


class ManageSubscriptionView(LoginRequiredMixin, View):
    """#357 — hands off to Stripe's hosted Customer Portal for cancel/
    plan-change/payment-method updates, same "let Stripe host the risky
    part" pattern as Checkout (#307/#308). The existing
    customer.subscription.deleted webhook handler already flips
    tier/is_active back to Free — a portal-initiated cancellation looks
    identical to Stripe as a Checkout-initiated one, no new webhook logic
    needed."""

    def post(self, request):
        account = request.account
        if not account or request.user != account.owner:
            messages.error(request, "Only the account owner can manage the subscription.")
            return redirect("core:profile")

        portal_url = _create_billing_portal_session(request, account)
        if portal_url is None:
            messages.error(
                request,
                "Subscription management isn't available right now — please try again shortly, or "
                "contact us at cnickerson@oakcitysoftwaresolutions.com.",
            )
            return redirect("core:profile")
        return redirect(portal_url)


class WeeklyDigestToggleView(LoginRequiredMixin, View):
    """#384 — owner-only single-checkbox account preference; no dedicated
    preferences page needed for v1."""

    def post(self, request):
        account = request.account
        if not account or request.user != account.owner:
            messages.error(request, "Only the account owner can manage this setting.")
            return redirect("core:profile")

        form = WeeklyDigestForm(request.POST, instance=account)
        if form.is_valid():
            form.save()
            messages.success(request, "Weekly digest preference updated.")
        return redirect("core:profile")


class OnboardingPlanView(LoginRequiredMixin, View):
    """Step 3: Free activates immediately; Family redirects to Stripe Checkout."""

    template_name = "core/onboarding_plan.html"

    def get(self, request):
        if not request.account:
            return redirect("core:dashboard")
        if request.account.onboarding_complete:
            return redirect("core:dashboard")

        if request.session.get("intended_plan") == "family":
            del request.session["intended_plan"]
            checkout_url = _create_family_checkout_session(request, request.account)
            if checkout_url is not None:
                return redirect(checkout_url)
            messages.error(
                request,
                "The Family plan isn't available for checkout right now — please try again shortly, or start on Free and upgrade later.",
            )

        return render(request, self.template_name)

    def post(self, request):
        account = request.account
        if not account:
            return redirect("core:dashboard")

        plan = request.POST.get("plan")

        if plan == "free":
            account.onboarding_complete = True
            account.save(update_fields=["onboarding_complete"])
            _send_welcome_email(account)
            messages.success(request, f"Welcome to Hey Famly, {account.name}!")
            return redirect("core:dashboard")

        if plan == "family":
            checkout_url = _create_family_checkout_session(request, account)
            if checkout_url is None:
                messages.error(
                    request,
                    "The Family plan isn't available for checkout right now — please try again "
                    "shortly, or start on Free and upgrade later.",
                )
                return redirect("core:onboarding_plan")
            return redirect(checkout_url)

        messages.error(request, "Please choose a plan to continue.")
        return redirect("core:onboarding_plan")


class OnboardingCompleteView(LoginRequiredMixin, View):
    """Stripe Checkout success_url target — marks onboarding done. The tier
    flip to 'family' itself happens async via the subscription.created
    webhook (#308); this view doesn't need to wait for it."""

    def get(self, request):
        account = request.account
        was_already_onboarded = bool(account) and account.onboarding_complete
        if account and not account.onboarding_complete:
            account.onboarding_complete = True
            account.save(update_fields=["onboarding_complete"])

        if was_already_onboarded:
            messages.success(request, "You're now on the Family plan! Your subscription is being activated.")
        else:
            if account:
                _send_welcome_email(account)
            messages.success(request, "Welcome to Hey Famly! Your subscription is being activated.")
        return redirect("core:dashboard")


# ── Email verification (#377) ────────────────────────────────────────────
# Gated by core.middleware.EmailVerificationMiddleware, which only starts
# blocking once request.account.onboarding_complete is True — the founder
# signup → invite → plan → complete flow itself is never interrupted.

class VerifyEmailPendingView(LoginRequiredMixin, TemplateView):
    """Landing spot the gate middleware redirects unverified users to."""

    template_name = "core/verify_email_pending.html"


class VerifyEmailConfirmView(LoginRequiredMixin, View):
    def get(self, request, uidb64, token):
        try:
            uid = int(force_str(urlsafe_base64_decode(uidb64)))
            user = User.objects.get(pk=uid)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            user = None

        if user is None or user != request.user or not email_verification_token.check_token(user, token):
            messages.error(request, "That verification link is invalid or has expired.")
            return redirect("core:verify_email_pending")

        EmailVerification.objects.filter(user=user).update(verified=True, verified_at=timezone.now())
        messages.success(request, "Email verified — you're all set.")
        return redirect("core:dashboard")


class ResendVerificationView(LoginRequiredMixin, View):
    @method_decorator(ratelimit(key="user", rate="3/m", method="POST", block=True))
    def post(self, request):
        send_verification_email(request, request.user)
        messages.success(request, f"Verification email sent to {request.user.email}.")
        return redirect("core:verify_email_pending")


# ── Profile ───────────────────────────────────────────────────────────────

class ProfileView(LoginRequiredMixin, View):
    """Name/email edit for the logged-in user (#312). Password change is
    handled separately by Django's built-in PasswordChangeView, already
    registered via django.contrib.auth.urls — just linked from here with
    app-styled templates (templates/registration/password_change_*.html)."""

    template_name = "core/profile.html"

    def get(self, request):
        from core.models import UserProfile  # noqa: PLC0415

        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        context = {
            "form": ProfileForm(instance=request.user),
            "avatar_form": AvatarForm(instance=profile),
            "avatar": profile.avatar,
        }
        if request.account and request.user == request.account.owner:
            context["digest_form"] = WeeklyDigestForm(instance=request.account)
        return render(request, self.template_name, context)

    def post(self, request):
        form = ProfileForm(request.POST, instance=request.user)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})
        form.save()
        messages.success(request, "Profile updated.")
        return redirect("core:profile")


class AvatarUploadView(LoginRequiredMixin, View):
    """#313 — separate endpoint from ProfileView so the name/email form
    doesn't need to become multipart/form-data."""

    def post(self, request):
        from core.models import UserProfile  # noqa: PLC0415

        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        form = AvatarForm(request.POST, request.FILES, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, "Avatar updated.")
        else:
            messages.error(request, "Couldn't update your avatar — please try a different image.")
        return redirect("core:profile")


def _send_password_changed_email(user):
    """#379 — Django's built-in flow only emails on password reset *request*,
    never after a password is actually changed (via reset or via the normal
    change-password form). Fired from both, so a compromised account whose
    password an attacker changes still generates a signal to the real owner."""
    try:
        send_mail(
            subject="Your Hey Famly password was changed",
            message=(
                f"Hi {user.first_name or user.username},\n\n"
                "This confirms your Hey Famly password was just changed.\n\n"
                "If this wasn't you, contact us immediately at "
                "cnickerson@oakcitysoftwaresolutions.com so we can help secure your account.\n\n"
                "— Hey Famly"
            ),
            from_email=None,
            recipient_list=[user.email],
        )
    except Exception:
        logger.exception("Failed to send password-changed email for user %s", user.pk)


class StyledPasswordChangeView(DjangoPasswordChangeView):
    """Overrides the plain default from django.contrib.auth.urls with the
    app-styled form/template — wired ahead of that include() in
    family_project/urls.py so this wins the `password_change` URL name."""

    form_class = PasswordChangeForm
    template_name = "registration/password_change_form.html"

    def form_valid(self, form):
        response = super().form_valid(form)
        _send_password_changed_email(self.request.user)
        return response


class StyledPasswordResetConfirmView(DjangoPasswordResetConfirmView):
    """Wired ahead of the auth.urls include in family_project/urls.py so this
    wins the `password_reset_confirm` URL name — purely to send the #379
    confirmation email; template/form behavior is otherwise untouched."""

    def form_valid(self, form):
        response = super().form_valid(form)
        _send_password_changed_email(self.user)
        return response


class DataExportView(LoginRequiredMixin, View):
    """Right to data portability (#319): account owner downloads a ZIP of
    CSVs covering every account-scoped model, built synchronously in-request."""

    def get(self, request):
        account = request.account
        if not account or request.user != account.owner:
            messages.error(request, "Only the account owner can export account data.")
            return redirect("core:profile")

        zip_bytes = build_export_zip(account)
        filename = f"{account.slug}-data-export-{timezone.now():%Y%m%d}.zip"
        response = HttpResponse(zip_bytes, content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


def _cancel_active_subscriptions(account):
    """Best-effort Stripe cleanup before deleting an account (#320) — without
    this, the customer's card would keep being charged, since deleting our
    local FamilyAccount/Customer rows has no effect on Stripe's side. Mirrors
    the inert-until-configured pattern used everywhere else Stripe is touched."""

    live_mode = getattr(settings, "STRIPE_LIVE_MODE", False)
    secret_key = getattr(settings, "STRIPE_LIVE_SECRET_KEY", "") if live_mode else getattr(settings, "STRIPE_TEST_SECRET_KEY", "")
    if not secret_key:
        return

    import stripe  # noqa: PLC0415
    from djstripe.models import Customer  # noqa: PLC0415

    stripe.api_key = secret_key
    customer = Customer.objects.filter(subscriber=account).first()
    if customer is None:
        return
    for subscription in customer.subscriptions.filter(status__in=["active", "trialing", "past_due"]):
        subscription.cancel()


def _send_account_deleted_email(account):
    """#380 — fired as the last step before the account and its data are
    actually gone, since account.email/account.name won't exist to read
    afterward. Best-effort only: a failed send must never block the delete
    the user explicitly confirmed with their password."""
    try:
        send_mail(
            subject=f'Your "{account.name}" account was deleted',
            message=(
                f"This confirms the \"{account.name}\" Hey Famly account and all of its data "
                f"(vehicles, properties, recipes, tasks, vacations, shopping lists) were "
                f"permanently deleted on {timezone.now():%B %d, %Y at %I:%M %p %Z}.\n\n"
                "If you didn't do this, contact us immediately at "
                "cnickerson@oakcitysoftwaresolutions.com.\n\n"
                "— Hey Famly"
            ),
            from_email=None,
            recipient_list=[account.email],
        )
    except Exception:
        logger.exception("Failed to send account-deleted email for account %s", account.pk)


class AccountDeleteView(LoginRequiredMixin, View):
    """Right-to-erasure (#320): the account owner permanently deletes their
    FamilyAccount and all cascading data. Immediate hard delete rather than a
    soft-delete + grace period — this is a household app, not one where an
    accidental-deletion recovery pipeline is worth the added complexity; the
    password re-entry is the safeguard against a stray click."""

    template_name = "core/account_delete_confirm.html"

    def get(self, request):
        account = request.account
        if not account or request.user != account.owner:
            messages.error(request, "Only the account owner can delete the family account.")
            return redirect("core:profile")
        return render(request, self.template_name, {"form": AccountDeleteConfirmForm()})

    def post(self, request):
        account = request.account
        if not account or request.user != account.owner:
            messages.error(request, "Only the account owner can delete the family account.")
            return redirect("core:profile")

        form = AccountDeleteConfirmForm(request.POST)
        if form.is_valid() and not request.user.check_password(form.cleaned_data["password"]):
            form.add_error("password", "Incorrect password.")

        if form.errors:
            return render(request, self.template_name, {"form": form})

        _cancel_active_subscriptions(account)
        account_name = account.name
        _send_account_deleted_email(account)
        logout(request)
        with transaction.atomic():
            # Before account.delete(), while history rows can still be traced
            # back to this account (Privacy Policy: deleted means deleted).
            purge_account_history(account)
            account.delete()
        messages.success(request, f'The "{account_name}" account and all its data have been permanently deleted.')
        return redirect("core:landing")


# ── Public marketing page ────────────────────────────────────────────────

class LandingPageView(TemplateView):
    """Public, no-login-required marketing page at `/` (#315) — root used to
    go straight to the login-gated dashboard with no public page at all."""

    template_name = "core/landing.html"

    def get(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("core:dashboard")
        return super().get(request, *args, **kwargs)


class PrivacyPolicyView(TemplateView):
    """Public legal page (#318/#321) — viewable whether logged in or not."""

    template_name = "core/privacy_policy.html"


class TermsOfServiceView(TemplateView):
    """Public legal page (#318) — viewable whether logged in or not."""

    template_name = "core/terms_of_service.html"


class RobotsTxtView(TemplateView):
    """#337 — allows crawling of the public marketing/legal pages, disallows
    the login-walled app. Plain robots.txt, not django-robots: only three
    public URLs exist, not worth a DB-backed rule editor for that."""

    template_name = "robots.txt"
    content_type = "text/plain"


class SitemapXmlView(TemplateView):
    """#337 — hand-rolled rather than django.contrib.sitemaps: that
    framework's URL/domain resolution depends on django.contrib.sites (a new
    installed app, a SITE_ID setting, and a Site row to keep in sync with
    the real domain), which is more moving parts than three static URLs
    justify."""

    template_name = "sitemap.xml"
    content_type = "application/xml"


class ManifestView(TemplateView):
    """#506 — web app manifest at /manifest.webmanifest so Chrome (Android)
    and Safari (iOS) can offer "Install"/"Add to Home Screen". Rendered from
    a template rather than served as a plain static file so the icon URLs
    go through {% static %} and pick up CompressedManifestStaticFilesStorage's
    hashed filenames in production."""

    template_name = "manifest.webmanifest"
    content_type = "application/manifest+json"


class ServiceWorkerView(TemplateView):
    """#506 — /sw.js must be served from the site root: a service worker's
    default scope is everything *below* the path it's served from, so
    registering one served out of /static/ could never control the whole
    app. Service-Worker-Allowed makes that scope explicit anyway."""

    template_name = "sw.js"
    content_type = "application/javascript"

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        response["Service-Worker-Allowed"] = "/"
        return response


class OfflineView(TemplateView):
    """#506 — branded fallback page sw.js shows for a navigation that fails
    with no network and nothing cached to serve instead."""

    template_name = "core/offline.html"


class GoogleSiteVerificationView(TemplateView):
    """Google Search Console's HTML-file verification method — the file
    must keep serving at this exact path indefinitely, even after
    verification succeeds, or Search Console re-flags the property as
    unverified."""

    template_name = "google6daa5175f98eb867.html"
    content_type = "text/plain"


class DashboardView(LoginRequiredMixin, TemplateView):
    """Daily command center (#325) — surfaces what's happening today, what
    needs to be done, and what needs attention, instead of bare module
    counts. See core/dashboard_data.py for the per-widget queries."""

    template_name = "core/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(build_dashboard_context(self.request))
        return context


class FaviconRedirectView(RedirectView):
    """Browsers request /favicon.ico on their own regardless of the
    <link rel="icon"> in base.html, which 404'd (#451). Resolved per request
    rather than at import so a missing static manifest can't break startup."""

    permanent = True

    def get_redirect_url(self, *args, **kwargs):
        return static("img/favicon.png")


class HealthCheckView(View):
    """#480 — /healthz/: 200 {"status":"ok"} when the DB answers a SELECT 1,
    503 {"status":"error"} when it doesn't. No auth, no session, no template."""

    def get(self, request):
        from django.db import connection  # noqa: PLC0415

        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
        except Exception:
            return JsonResponse({"status": "error"}, status=503)
        return JsonResponse({"status": "ok"})
