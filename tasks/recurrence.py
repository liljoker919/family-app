"""#425 — repeating tasks.

Completing a repeating task leaves it in the Completed column (so the
history of who did it, when, stays put) and creates a fresh To Do copy due
on the next occurrence. Each task spawns at most one successor, so
reopening and re-completing it never duplicates next week's chore.
"""

from datetime import date

from django.db import transaction

from calendar_events.recurrence import next_due_date

from .models import FamilyTask

COPIED_FIELDS = [
    "account_id", "title", "description", "priority", "assigned_member_id", "assigned_to_id",
    "maintenance_project_id", "recurrence", "recurrence_interval", "recurrence_weekdays", "recurrence_until",
]


def next_due(task, today=None):
    """The next due date after `task`'s, skipping occurrences already in the
    past — a weekly chore finished three weeks late comes back due this
    week, not as three overdue copies. None when the series has ended."""
    if not task.recurrence or not task.due_date:
        return None
    today = today or date.today()
    after = task.due_date
    while True:
        nxt = next_due_date(
            task.recurrence, task.recurrence_interval, task.recurrence_weekdays,
            anchor=task.due_date, until=task.recurrence_until, after=after,
        )
        if nxt is None or nxt >= today:
            return nxt
        after = nxt


def spawn_next(task, today=None):
    """Create the next instance of a completed repeating task. Returns it, or
    None when there's nothing to create (not repeating, not completed,
    series over, or a successor already exists)."""
    if task.status != "COMPLETED" or not task.recurrence:
        return None
    with transaction.atomic():
        # Lock the row so two quick clicks on "Done" can't both spawn.
        locked = FamilyTask.objects.select_for_update().get(pk=task.pk)
        if locked.next_instances.exists():
            return None
        due = next_due(locked, today=today)
        if due is None:
            return None
        nxt = FamilyTask(status="TODO", due_date=due, previous=locked)
        for field in COPIED_FIELDS:
            setattr(nxt, field, getattr(locked, field))
        nxt.recurrence_weekdays = list(locked.recurrence_weekdays or [])
        nxt.save()
        return nxt
