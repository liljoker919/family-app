from django.contrib.auth import get_user_model
from django.db import models
from simple_history.models import HistoricalRecords

User = get_user_model()

_PRIORITY_ORDER = {"urgent": 0, "high": 1, "medium": 2, "low": 3}


class FamilyTask(models.Model):
    account = models.ForeignKey(
        "core.FamilyAccount",
        on_delete=models.CASCADE,
        related_name="tasks",
    )
    STATUS_CHOICES = [
        ("TODO", "To Do"),
        ("IN_PROGRESS", "In Progress"),
        ("COMPLETED", "Completed"),
    ]
    PRIORITY_CHOICES = [
        ("urgent", "Urgent"),
        ("high", "High"),
        ("medium", "Medium"),
        ("low", "Low"),
    ]

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="TODO")
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default="medium")
    assigned_to = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="family_tasks",
    )
    # #425 — who it's for. A FamilyMember rather than a User, so a task can go
    # to a kid with no login. assigned_to is the old User column, kept in
    # sync by the form (expand/contract: dropped in a later release, see
    # docs/deploy/migrations.md).
    assigned_member = models.ForeignKey(
        "core.FamilyMember",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tasks",
    )
    due_date = models.DateField(null=True, blank=True)

    # #425 — repeating tasks. Same vocabulary as CalendarEvent (#424); the
    # due date is the anchor. Completing a repeating task spawns the next
    # instance (see tasks.recurrence.spawn_next), linked through `previous`.
    RECURRENCE_CHOICES = [
        ("", "Does not repeat"),
        ("daily", "Daily"),
        ("weekly", "Weekly"),
        ("monthly", "Monthly"),
        ("yearly", "Yearly"),
    ]
    recurrence = models.CharField(max_length=10, choices=RECURRENCE_CHOICES, blank=True, default="")
    recurrence_interval = models.PositiveSmallIntegerField(default=1)
    recurrence_weekdays = models.JSONField(default=list, blank=True)
    recurrence_until = models.DateField(null=True, blank=True)
    previous = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="next_instances",
    )
    maintenance_project = models.ForeignKey(
        "property.MaintenanceProject",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tasks",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return self.title

    @property
    def is_recurring(self):
        return bool(self.recurrence)

    @property
    def recurrence_label(self):
        from calendar_events.recurrence import describe  # noqa: PLC0415

        return describe(self)

    @property
    def assignee_name(self):
        """Member first; falls back to the legacy User column for rows the
        backfill couldn't match to a member."""
        if self.assigned_member_id:
            return self.assigned_member.name
        if self.assigned_to_id:
            return self.assigned_to.get_full_name() or self.assigned_to.username
        return ""


class TaskComment(models.Model):
    task = models.ForeignKey(FamilyTask, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="task_comments")
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"Comment by {self.author} on {self.task}"
