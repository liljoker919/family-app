from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect

from core.models import FamilyAccount


class SubscriptionRequiredMixin:
    """Gates a view to accounts on the Family tier, redirecting Free-tier
    (or account-less) users to the upgrade page instead of raising.

    Apply after LoginRequiredMixin so anonymous users still hit the login
    redirect first, e.g.:
        class VehicleListView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountScopedMixin, ListView):
    """

    def dispatch(self, request, *args, **kwargs):
        account = request.account
        if not account or account.tier != FamilyAccount.TIER_FAMILY:
            return redirect("core:upgrade_required")
        return super().dispatch(request, *args, **kwargs)


class AccountScopedMixin:
    """Scopes ListView/DetailView/UpdateView/DeleteView querysets to request.account.

    Set account_lookup for models that reach their account via a parent FK
    instead of their own field, e.g. account_lookup = "vehicle__account" for
    a model whose tenant is determined by vehicle.account.
    """

    account_lookup = "account"

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request.account:
            # account is nullable until a later migration makes it required —
            # filtering by account=None here would match legacy/orphaned rows
            # instead of correctly showing nothing.
            return qs.none()
        return qs.filter(**{self.account_lookup: self.request.account})


class StudentOwnScopedMixin:
    """#405 — stacked on top of AccountScopedMixin for the Assignment views a
    student-role user can actually reach (StudentAccessMiddleware already
    keeps them out of everything else): further restricts the queryset to
    their own Student record (Student.for_user, via FamilyMember.user), so a kid can
    never see or touch a sibling's assignments. A no-op for owner/member
    roles — they keep seeing the whole family's data.

    Set student_lookup for a model that reaches its student via a different
    field than a direct "student" FK.
    """

    student_lookup = "student"

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self.request, "membership_role", None) != "student":
            return qs
        from school.models import Student  # noqa: PLC0415 — school depends on core

        own_student = Student.for_user(self.request.user, self.request.account)
        if own_student is None:
            return qs.none()
        return qs.filter(**{self.student_lookup: own_student})


class AccountStampMixin:
    """Stamps request.account onto new objects in CreateView.form_valid()."""

    def form_valid(self, form):
        if not self.request.account:
            raise PermissionDenied("No active family account found.")
        form.instance.account = self.request.account
        return super().form_valid(form)


def get_scoped_object_or_404(model, account, **kwargs):
    """get_object_or_404 scoped to account, safe against account=None.

    Use for parent-object lookups in child-model CreateViews (e.g. looking
    up the Vehicle a new VehicleService belongs to) instead of a bare
    get_object_or_404(Model, pk=..., account=self.request.account), which
    would match legacy/orphaned rows if account is None.
    """
    if not account:
        raise Http404
    return get_object_or_404(model, account=account, **kwargs)
