from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User

from .models import EmailVerification, FamilyAccount, FamilyMember, FamilyMembership

admin.site.unregister(User)


@admin.register(FamilyAccount)
class FamilyAccountAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "owner", "tier", "comped", "is_active", "created_at"]
    list_filter = ["is_active", "tier", "comped"]
    search_fields = ["name", "slug", "owner__username", "owner__email"]


@admin.register(EmailVerification)
class EmailVerificationAdmin(admin.ModelAdmin):
    list_display = ["user", "verified", "verified_at"]
    list_filter = ["verified"]
    search_fields = ["user__username", "user__email"]


@admin.register(FamilyMembership)
class FamilyMembershipAdmin(admin.ModelAdmin):
    list_display = ["user", "account", "role", "joined_at"]
    list_filter = ["role"]
    search_fields = ["user__username", "account__name"]


@admin.register(FamilyMember)
class FamilyMemberAdmin(admin.ModelAdmin):
    list_display = ["name", "account", "is_kid", "user", "color", "sort_order"]
    list_filter = ["is_kid"]
    search_fields = ["name", "account__name", "user__username"]
    raw_id_fields = ["account", "user"]


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ["username", "email", "first_name", "last_name", "is_active", "is_staff", "last_login", "date_joined"]
    list_filter = ["is_active", "is_staff", "is_superuser"]
    search_fields = ["username", "email", "first_name", "last_name"]
    ordering = ["username"]
    readonly_fields = ["last_login", "date_joined"]

    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("Personal info", {"fields": ("first_name", "last_name", "email")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser")}),
        ("Activity", {"fields": ("last_login", "date_joined")}),
    )

    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("username", "email", "first_name", "last_name", "password1", "password2", "is_active", "is_staff"),
        }),
    )


from .models import KidLoginConsent  # noqa: E402


@admin.register(KidLoginConsent)
class KidLoginConsentAdmin(admin.ModelAdmin):
    list_display = ["kid_name", "kid_username", "granted_by_username", "account", "granted_at", "policy_version"]
    search_fields = ["kid_name", "kid_username", "granted_by_username", "account__name"]
    readonly_fields = [f.name for f in KidLoginConsent._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
