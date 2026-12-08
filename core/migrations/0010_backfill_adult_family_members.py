"""#426 — one FamilyMember per existing adult login (owner/member role).

New adult logins get theirs from core.signals; this covers everyone who
joined before FamilyMember existed. Kids are backfilled from Student in
school/0006.
"""

from django.db import migrations

# Frozen copy of core.models.MEMBER_COLOR_PALETTE — migrations must not
# import from live model code.
PALETTE = ["#3B82F6", "#EF4444", "#10B981", "#F59E0B", "#8B5CF6", "#EC4899", "#14B8A6", "#F97316"]


def backfill(apps, schema_editor):
    FamilyMember = apps.get_model("core", "FamilyMember")
    FamilyMembership = apps.get_model("core", "FamilyMembership")

    memberships = FamilyMembership.objects.filter(role__in=("owner", "member")).select_related("user")
    by_account = {}
    for m in memberships:
        by_account.setdefault(m.account_id, []).append(m)

    for account_id, rows in by_account.items():
        rows.sort(key=lambda m: (m.role != "owner", m.joined_at, m.id))  # owner first
        existing = FamilyMember.objects.filter(account_id=account_id).count()
        for i, m in enumerate(rows, start=existing):
            if FamilyMember.objects.filter(account_id=account_id, user_id=m.user_id).exists():
                continue
            full = f"{m.user.first_name} {m.user.last_name}".strip()
            FamilyMember.objects.create(
                account_id=account_id,
                user_id=m.user_id,
                name=full or m.user.username,
                is_kid=False,
                color=PALETTE[i % len(PALETTE)],
                sort_order=i + 1,
            )


def unbackfill(apps, schema_editor):
    apps.get_model("core", "FamilyMember").objects.filter(is_kid=False).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0009_familymember")]

    operations = [migrations.RunPython(backfill, unbackfill)]
