"""#426 — keeps adult FamilyMember rows in step with FamilyMembership.

Every adult login (owner/member role) gets a FamilyMember so it can be
assigned chores, colored on the calendar, etc. Kids are different: their
FamilyMember exists first (created with their Student, or by a parent on the
Family page) and a login is attached later, so the "student" role is skipped
here and the kid's member is never deleted when their login is revoked.
"""

from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver

from .models import FamilyMember, FamilyMembership, member_display_name

ADULT_ROLES = ("owner", "member")


@receiver(post_save, sender=FamilyMembership)
def create_member_for_adult_login(sender, instance, created, **kwargs):
    if not created or instance.role not in ADULT_ROLES:
        return
    FamilyMember.objects.get_or_create(
        account_id=instance.account_id,
        user_id=instance.user_id,
        defaults={"name": member_display_name(instance.user), "is_kid": False},
    )


@receiver(pre_delete, sender=FamilyMembership)
def remove_member_for_adult_login(sender, instance, **kwargs):
    """pre_delete, not post_delete: when a User is deleted, Django sends all
    pre_delete signals before it nulls FamilyMember.user (SET_NULL), so this
    is the last point where the member can still be found by user."""
    if instance.role not in ADULT_ROLES:
        return
    FamilyMember.objects.filter(account_id=instance.account_id, user_id=instance.user_id, is_kid=False).delete()
