from django.contrib import admin

from .models import ShoppingItem, ShoppingList


@admin.register(ShoppingItem)
class ShoppingItemAdmin(admin.ModelAdmin):
    list_display = ("name", "shopping_list", "quantity", "unit", "category", "checked", "source_recipe", "added_at")
    list_filter = ("category", "checked")
    search_fields = ("name",)


@admin.register(ShoppingList)
class ShoppingListAdmin(admin.ModelAdmin):
    list_display = ("name", "account", "kind", "sort_order", "created_at")
    list_filter = ("kind",)
    search_fields = ("name", "account__name")
