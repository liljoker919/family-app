from django.contrib import admin

from .models import DisplayDevice


@admin.register(DisplayDevice)
class DisplayDeviceAdmin(admin.ModelAdmin):
    list_display = ("name", "account", "paired_at", "last_seen_at", "created_at")
    list_select_related = ("account",)
    search_fields = ("name", "account__name")
    readonly_fields = ("token_hash", "pairing_code", "pairing_expires_at", "paired_at", "last_seen_at", "created_at")
