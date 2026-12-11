"""#428 — chore chart: repeating chores assigned to family members (not
logins), ticked off once per member per day, with history."""

import datetime

from django.conf import settings
from django.db import models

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
