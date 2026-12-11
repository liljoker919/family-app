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


from .models import Redemption, Reward, StarEntry  # noqa: E402


@admin.register(Reward)
class RewardAdmin(admin.ModelAdmin):
    list_display = ["title", "account", "cost", "is_active"]
    search_fields = ["title", "account__name"]


@admin.register(Redemption)
class RedemptionAdmin(admin.ModelAdmin):
    list_display = ["title", "member", "cost", "status", "requested_at", "decided_at"]
    list_filter = ["status"]
    raw_id_fields = ["member", "reward", "requested_by", "decided_by"]


@admin.register(StarEntry)
class StarEntryAdmin(admin.ModelAdmin):
    list_display = ["member", "amount", "kind", "note", "created_at"]
    list_filter = ["kind"]
    raw_id_fields = ["member", "completion", "redemption", "created_by"]
