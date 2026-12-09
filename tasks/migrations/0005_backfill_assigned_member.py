"""#425 — point existing tasks at the assignee's FamilyMember. assigned_to
stays (expand/contract); rows whose user has no member in the task's
account are left alone and keep displaying via the legacy column."""

from django.db import migrations


def forwards(apps, schema_editor):
    FamilyTask = apps.get_model("tasks", "FamilyTask")
    FamilyMember = apps.get_model("core", "FamilyMember")

    members = {
        (m.account_id, m.user_id): m.pk
        for m in FamilyMember.objects.filter(user__isnull=False).only("pk", "account_id", "user_id")
    }
    for task in FamilyTask.objects.filter(assigned_to__isnull=False, assigned_member__isnull=True).only(
        "pk", "account_id", "assigned_to_id"
    ):
        member_id = members.get((task.account_id, task.assigned_to_id))
        if member_id:
            FamilyTask.objects.filter(pk=task.pk).update(assigned_member_id=member_id)


def backwards(apps, schema_editor):
    apps.get_model("tasks", "FamilyTask").objects.update(assigned_member=None)


class Migration(migrations.Migration):

    dependencies = [
        ("tasks", "0004_recurring_tasks_and_member"),
        ("core", "0010_backfill_adult_family_members"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
