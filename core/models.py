from django.conf import settings
from django.db import models
from django.utils.text import slugify


class FamilyAccount(models.Model):
    TIER_FREE = "free"
    TIER_FAMILY = "family"
    TIER_CHOICES = [(TIER_FREE, "Free"), (TIER_FAMILY, "Family")]

    name = models.CharField(max_length=255)
    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="owned_account",
    )
    slug = models.SlugField(unique=True)
    is_active = models.BooleanField(default=True)
    tier = models.CharField(max_length=10, choices=TIER_CHOICES, default=TIER_FREE)
    # #389 — full Family access without a subscription (beta families, the
    # E2E test account). Kept apart from `tier` so it never looks like revenue:
    # `tier` tracks what Stripe says, `comped` is a staff decision.
    comped = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Give Family-plan access for free. Not counted as a paying account.",
    )
    comp_note = models.CharField(
        max_length=255,
        blank=True,
        db_default="",
        help_text="Why this account is comped, e.g. \"beta feedback family, via Facebook group\".",
    )
    onboarding_complete = models.BooleanField(default=False)
    email_weekly_digest = models.BooleanField(
        default=True,
        help_text="Send the account owner a weekly email summarizing overdue tasks and upcoming maintenance (#384).",
    )
    # #430 — optional money value of one star, for kids' allowance. Blank
    # means stars are just stars.
    allowance_per_star = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    @property
    def has_family_access(self):
        """Use this for every paywall check, never `tier` alone (#389)."""
        return self.tier == self.TIER_FAMILY or self.comped

    @property
    def is_paying(self):
        """A real Family subscriber (for revenue counts); comped accounts aren't."""
        return self.tier == self.TIER_FAMILY

    @property
    def email(self):
        # dj-stripe's Customer.get_or_create() requires the subscriber model
        # to have an email — the owner's is the natural choice here.
        return self.owner.email

    @classmethod
    def generate_unique_slug(cls, name):
        base = slugify(name) or "family"
        slug = base
        suffix = 2
        while cls.objects.filter(slug=slug).exists():
            slug = f"{base}-{suffix}"
            suffix += 1
        return slug


class EmailVerification(models.Model):
    """#377 — created only for the account founder at signup (invited members
    already prove ownership of their email by clicking the invite link, so
    they never get a row here). Absence of a row for a user is treated as
    "verified" everywhere this is checked."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="email_verification",
    )
    verified = models.BooleanField(default=False)
    verified_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.user} ({'verified' if self.verified else 'unverified'})"


class FamilyMembership(models.Model):
    ROLE_CHOICES = [("owner", "Owner"), ("member", "Member"), ("student", "Student")]

    account = models.ForeignKey(FamilyAccount, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default="member")
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["account", "user"], name="unique_account_user_membership"),
        ]

    def __str__(self):
        return f"{self.user} — {self.account} ({self.role})"


MEMBER_COLOR_PALETTE = [
    "#3B82F6",  # blue
    "#EF4444",  # red
    "#10B981",  # green
    "#F59E0B",  # amber
    "#8B5CF6",  # violet
    "#EC4899",  # pink
    "#14B8A6",  # teal
    "#F97316",  # orange
]


def next_member_color(account_id):
    """Rotates through MEMBER_COLOR_PALETTE so each new member in a family
    gets a distinct default color until the palette wraps."""
    count = FamilyMember.objects.filter(account_id=account_id).count()
    return MEMBER_COLOR_PALETTE[count % len(MEMBER_COLOR_PALETTE)]


class FamilyMember(models.Model):
    """#426 — a person in the household, adult or kid, with or without a
    login. This is what chores, routines, colors and assignment hang off;
    a FamilyMembership is only the *login's* role in the account.

    - Adults with a login are created automatically from their
      FamilyMembership (see core.signals) and removed when it goes away.
    - Kids are is_kid=True. A kid's login (#404/#407) lives on `user` here,
      SET_NULL so revoking access never removes the kid or their history.
    - Anyone can also exist with no login at all (a toddler, a grandparent).
    """

    account = models.ForeignKey(FamilyAccount, on_delete=models.CASCADE, related_name="family_members")
    name = models.CharField(max_length=100)
    color = models.CharField(max_length=7, blank=True)
    emoji = models.CharField(max_length=8, blank=True)
    is_kid = models.BooleanField(default=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="family_members",
    )
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["account", "user"], name="unique_account_user_family_member"),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self._state.adding and self.account_id:
            if not self.color:
                self.color = next_member_color(self.account_id)
            if not self.sort_order:
                last = (
                    FamilyMember.objects.filter(account_id=self.account_id)
                    .order_by("-sort_order")
                    .values_list("sort_order", flat=True)
                    .first()
                )
                self.sort_order = (last or 0) + 1
        super().save(*args, **kwargs)
        # Student.name mirrors this name until Student.name is dropped in a
        # follow-up; .update() so neither save() recurses into the other.
        from school.models import Student  # noqa: PLC0415 — avoid import cycle

        Student.objects.filter(member=self).exclude(name=self.name).update(name=self.name)

    @property
    def initial(self):
        return self.name[:1].upper()


def member_display_name(user):
    full = user.get_full_name().strip()
    return full or user.username


class UserProfile(models.Model):
    """#313 — a companion model rather than a custom User model: the stock
    auth.User can't take new fields directly, and this app has never needed
    a custom user model for anything else. Absence of a row (or a row with
    no avatar) is the normal/default state — every user has one implicitly,
    just with a placeholder shown in the UI."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    avatar = models.ImageField(upload_to="avatars/", blank=True, null=True)
    # #459 — the newest What's New entry this user has opened; the sidebar
    # shows a dot while a newer entry exists. Null = never opened (falls
    # back to the date they joined, so new users don't see old news).
    whats_new_seen_at = models.DateField(null=True, blank=True)  # superseded by whats_new_seen_id; drop later
    # The id of the newest WhatsNew entry this user has opened. Ids, not
    # dates, so two updates shipped on the same day both get noticed.
    whats_new_seen_id = models.PositiveIntegerField(null=True, blank=True)

    def __str__(self):
        return f"{self.user}'s profile"


# Bump when the Privacy Policy's children's section changes; consent records
# store the version the parent agreed to.
PRIVACY_POLICY_VERSION = "2026-12-13"


class KidLoginConsent(models.Model):
    """A parent's consent, recorded when they create a kid login (COPPA
    direct notice + verifiable parental consent). Snapshots the names so the
    record survives the login, member or parent being deleted; it goes only
    when the whole family account is deleted."""

    account = models.ForeignKey(FamilyAccount, on_delete=models.CASCADE, related_name="kid_login_consents")
    member = models.ForeignKey("FamilyMember", null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="login_consents")
    kid_name = models.CharField(max_length=100)
    kid_username = models.CharField(max_length=150)
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    granted_by_username = models.CharField(max_length=150)
    granted_at = models.DateTimeField(auto_now_add=True)
    policy_version = models.CharField(max_length=20)

    class Meta:
        ordering = ["-granted_at"]

    def __str__(self):
        return f"{self.granted_by_username} for {self.kid_name} ({self.policy_version})"
