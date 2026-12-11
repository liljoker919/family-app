from django.contrib import admin

from .models import Chore, ChoreCompletion


@admin.register(Chore)
class ChoreAdmin(admin.ModelAdmin):
    list_display = ["title", "account", "repeat", "is_active", "start_date"]
    list_filter = ["repeat", "is_active"]
    search_fields = ["title", "account__name"]
    filter_horizontal = ["assignees"]


@admin.register(ChoreCompletion)
class ChoreCompletionAdmin(admin.ModelAdmin):
    list_display = ["chore", "member", "date", "completed_by", "completed_at"]
    list_filter = ["date"]
    raw_id_fields = ["chore", "member", "completed_by"]
