"""#426 step 2 of 3 — give every Student a kid FamilyMember and move the
kid's login (Student.user) onto FamilyMember.user. Reversible: the reverse
copies the login back onto Student.user and removes the kid members."""

from django.db import migrations

# Frozen copy of core.models.MEMBER_COLOR_PALETTE.
PALETTE = ["#3B82F6", "#EF4444", "#10B981", "#F59E0B", "#8B5CF6", "#EC4899", "#14B8A6", "#F97316"]


def forwards(apps, schema_editor):
    FamilyMember = apps.get_model("core", "FamilyMember")
    Student = apps.get_model("school", "Student")

    for student in Student.objects.filter(member__isnull=True).order_by("account_id", "id"):
        member = None
        if student.user_id:
            # Defensive: a kid login should never also be an adult member,
            # but if one is, reuse that row instead of breaking the
            # (account, user) unique constraint.
            member = FamilyMember.objects.filter(account_id=student.account_id, user_id=student.user_id).first()
        if member is None:
            count = FamilyMember.objects.filter(account_id=student.account_id).count()
            member = FamilyMember.objects.create(
                account_id=student.account_id,
                name=student.name,
                is_kid=True,
                user_id=student.user_id,
                color=PALETTE[count % len(PALETTE)],
                sort_order=count + 1,
            )
        else:
            member.is_kid = True
            member.save(update_fields=["is_kid"])
        student.member_id = member.id
        student.save(update_fields=["member"])


def backwards(apps, schema_editor):
    FamilyMember = apps.get_model("core", "FamilyMember")
    Student = apps.get_model("school", "Student")

    kid_member_ids = []
    for student in Student.objects.exclude(member__isnull=True).select_related("member"):
        student.user_id = student.member.user_id
        kid_member_ids.append(student.member_id)
        student.member_id = None
        student.save(update_fields=["user", "member"])
    FamilyMember.objects.filter(id__in=kid_member_ids, is_kid=True).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0010_backfill_adult_family_members"),
        ("school", "0005_student_member"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
