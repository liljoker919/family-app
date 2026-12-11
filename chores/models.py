"""#428 — chore chart: repeating chores assigned to family members (not
logins), ticked off once per member per day, with history."""

import datetime

from django.conf import settings
from django.db import models
from django.db.models import Sum

from calendar_events.recurrence import WEEKDAY_CODES


class Chore(models.Model):
    REPEAT_DAILY = "daily"
    REPEAT_WEEKLY = "weekly"
    REPEAT_ONCE = "once"
    REPEAT_CHOICES = [
        (REPEAT_DAILY, "Every day"),
        (REPEAT_WEEKLY, "On certain days of the week"),
        (REPEAT_ONCE, "Just once"),
    ]

    account = models.ForeignKey("core.FamilyAccount", on_delete=models.CASCADE, related_name="chores")
    title = models.CharField(max_length=100)
    emoji = models.CharField(max_length=8, blank=True)
    assignees = models.ManyToManyField("core.FamilyMember", related_name="chores")
    repeat = models.CharField(max_length=10, choices=REPEAT_CHOICES, default=REPEAT_DAILY)
    # Weekday codes ("mon"..."sun") for REPEAT_WEEKLY.
    weekdays = models.JSONField(default=list, blank=True)
    # First day it shows up; for REPEAT_ONCE, the only day.
    start_date = models.DateField(default=datetime.date.today)
    end_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True, help_text="Paused chores don't show on the chart.")
    # #430 — stars each person earns for ticking it off. db_default so code
    # still running mid-deploy can create chores (expand/contract).
    stars = models.PositiveSmallIntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["title", "id"]

    def __str__(self):
        return self.title

    def is_due_on(self, day):
        if not self.is_active or day < self.start_date:
            return False
        if self.end_date and day > self.end_date:
            return False
        if self.repeat == self.REPEAT_ONCE:
            return day == self.start_date
        if self.repeat == self.REPEAT_WEEKLY:
            return WEEKDAY_CODES[day.weekday()] in (self.weekdays or [])
        return True

    @property
    def schedule_label(self):
        if self.repeat == self.REPEAT_ONCE:
            return f"Once, {self.start_date:%b} {self.start_date.day}"
        if self.repeat == self.REPEAT_WEEKLY:
            days = [c.capitalize() for c in WEEKDAY_CODES if c in (self.weekdays or [])]
            if days == ["Mon", "Tue", "Wed", "Thu", "Fri"]:
                return "Weekdays"
            if days == ["Sat", "Sun"]:
                return "Weekends"
            return ", ".join(days) or "No days picked"
        return "Every day"


class ChoreCompletion(models.Model):
    """One tick: this member did this chore on this day."""

    chore = models.ForeignKey(Chore, on_delete=models.CASCADE, related_name="completions")
    member = models.ForeignKey("core.FamilyMember", on_delete=models.CASCADE, related_name="chore_completions")
    date = models.DateField()
    completed_at = models.DateTimeField(auto_now_add=True)
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )

    class Meta:
        ordering = ["-date", "-completed_at"]
        constraints = [
            models.UniqueConstraint(fields=["chore", "member", "date"], name="unique_chore_member_day"),
        ]
        indexes = [models.Index(fields=["member", "date"])]

    def __str__(self):
        return f"{self.chore} — {self.member} — {self.date}"


# ── Stars & rewards (#430) ────────────────────────────────────────────────


class Reward(models.Model):
    """Something a kid can spend stars on, set up by a parent."""

    account = models.ForeignKey("core.FamilyAccount", on_delete=models.CASCADE, related_name="rewards")
    title = models.CharField(max_length=100)
    emoji = models.CharField(max_length=8, blank=True)
    cost = models.PositiveIntegerField(help_text="Stars it costs.")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["cost", "title"]

    def __str__(self):
        return self.title


class Redemption(models.Model):
    """A request to spend stars on a reward. Stars only leave the balance
    when a parent approves it (#430)."""

    STATUS_PENDING = "pending"
    STATUS_APPROVED = "approved"
    STATUS_DENIED = "denied"
    STATUS_CHOICES = [(STATUS_PENDING, "Waiting"), (STATUS_APPROVED, "Approved"), (STATUS_DENIED, "Not this time")]

    account = models.ForeignKey("core.FamilyAccount", on_delete=models.CASCADE, related_name="redemptions")
    member = models.ForeignKey("core.FamilyMember", on_delete=models.CASCADE, related_name="redemptions")
    reward = models.ForeignKey(Reward, null=True, blank=True, on_delete=models.SET_NULL, related_name="redemptions")
    # Copied from the reward so history survives the reward being edited or deleted.
    title = models.CharField(max_length=100)
    cost = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-requested_at"]

    def __str__(self):
        return f"{self.member} — {self.title} ({self.get_status_display()})"


class StarEntry(models.Model):
    """The star ledger: every change to a member's balance is one row, so the
    balance is always the sum and every star can be traced."""

    KIND_CHORE = "chore"
    KIND_ADJUST = "adjust"
    KIND_REWARD = "reward"
    KIND_PAYOUT = "payout"
    KIND_CHOICES = [
        (KIND_CHORE, "Chore"),
        (KIND_ADJUST, "Adjusted by a parent"),
        (KIND_REWARD, "Reward"),
        (KIND_PAYOUT, "Allowance paid"),
    ]

    account = models.ForeignKey("core.FamilyAccount", on_delete=models.CASCADE, related_name="star_entries")
    member = models.ForeignKey("core.FamilyMember", on_delete=models.CASCADE, related_name="star_entries")
    amount = models.IntegerField()
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    # Unticking a chore deletes its completion, which takes its stars with it.
    completion = models.OneToOneField(ChoreCompletion, null=True, blank=True, on_delete=models.CASCADE,
                                      related_name="star_entry")
    redemption = models.OneToOneField(Redemption, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="star_entry")
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name_plural = "star entries"

    def __str__(self):
        return f"{self.member}: {self.amount:+d} ({self.get_kind_display()})"

    @classmethod
    def balance(cls, member):
        return cls.objects.filter(member=member).aggregate(total=Sum("amount"))["total"] or 0

    @classmethod
    def balances(cls, account):
        """{member_id: balance} for a whole family in one query."""
        return dict(
            cls.objects.filter(account=account).values_list("member").annotate(total=Sum("amount"))
            .values_list("member", "total")
        )
