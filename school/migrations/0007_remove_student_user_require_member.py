import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """#426 step 3 of 3 — the login now lives on FamilyMember.user, so drop
    Student.user and make Student.member required."""

    dependencies = [("school", "0006_backfill_student_members")]

    operations = [
        migrations.RemoveField(model_name="historicalstudent", name="user"),
        migrations.RemoveField(model_name="student", name="user"),
        migrations.AlterField(
            model_name="student",
            name="member",
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="student",
                to="core.familymember",
            ),
        ),
    ]
