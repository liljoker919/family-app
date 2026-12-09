import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """#426 step 1 of 3 — add Student.member as nullable so 0006 can fill it."""

    dependencies = [
        ("core", "0009_familymember"),
        ("school", "0004_historicalstudent_user_student_user"),
    ]

    operations = [
        migrations.AddField(
            model_name="historicalstudent",
            name="member",
            field=models.ForeignKey(
                blank=True,
                db_constraint=False,
                null=True,
                on_delete=django.db.models.deletion.DO_NOTHING,
                related_name="+",
                to="core.familymember",
            ),
        ),
        migrations.AddField(
            model_name="student",
            name="member",
            field=models.OneToOneField(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="student",
                to="core.familymember",
            ),
        ),
    ]
