"""#448 — who may do what, for kid logins vs. parents.

The URL-level allowlist lives in StudentAccessMiddleware (kids can only reach
the views listed there). These helpers are the object-level half: once a kid
*can* reach a "tick off" view, they may only tick off their own items, even
though the shared chart shows everyone's. See docs/KID_PERMISSIONS.md.
"""

from django.core.exceptions import PermissionDenied

from .models import FamilyMember

KID_ROLE = "student"


def is_kid(request):
    return request.membership_role == KID_ROLE


def own_member(request):
    """The FamilyMember for the signed-in login in this family, or None."""
    account = request.account
    if not account or not request.user.is_authenticated:
        return None
    if not hasattr(request, "_own_member"):
        request._own_member = FamilyMember.objects.filter(account=account, user=request.user).first()
    return request._own_member


def can_manage(request):
    """Create, edit or delete family things: parents only."""
    return bool(request.account) and not is_kid(request)


def can_tick_for(request, member):
    """May this login tick off (complete) an item assigned to `member`?

    Parents: anything in their own family. Kids: only their own items; a
    sibling's chore is visible on the shared chart but not theirs to tick.
    `member=None` means unassigned / whole family, which only parents tick.
    """
    account = request.account
    if not account:
        return False
    if member is not None and member.account_id != account.pk:
        return False
    if not is_kid(request):
        return True
    mine = own_member(request)
    return member is not None and mine is not None and member.pk == mine.pk


def require_tick_for(request, member):
    if not can_tick_for(request, member):
        raise PermissionDenied("You can only tick off your own items.")
