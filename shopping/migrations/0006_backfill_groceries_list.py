"""#431 — every family with items gets a "Groceries" list holding them.
Families without items get theirs lazily (ShoppingList.default_for)."""

from django.db import migrations


def forwards(apps, schema_editor):
    ShoppingItem = apps.get_model("shopping", "ShoppingItem")
    ShoppingList = apps.get_model("shopping", "ShoppingList")

    account_ids = (
        ShoppingItem.objects.filter(shopping_list__isnull=True).values_list("account_id", flat=True).distinct()
    )
    for account_id in list(account_ids):
        groceries = (
            ShoppingList.objects.filter(account_id=account_id, kind="grocery").order_by("sort_order", "id").first()
            or ShoppingList.objects.create(account_id=account_id, name="Groceries", kind="grocery", sort_order=1)
        )
        ShoppingItem.objects.filter(account_id=account_id, shopping_list__isnull=True).update(shopping_list=groceries)


def backwards(apps, schema_editor):
    # Items survive (the FK is nullable); only the lists go.
    apps.get_model("shopping", "ShoppingItem").objects.update(shopping_list=None)
    apps.get_model("shopping", "ShoppingList").objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [("shopping", "0005_shopping_lists")]

    operations = [migrations.RunPython(forwards, backwards)]
