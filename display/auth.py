"""#432 — the display's own sign-in: a device token in a cookie, accepted by
the /display/ views and nothing else. Every other view still needs a real
login, so a wall tablet can't reach admin, billing, profile or delete pages."""

from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from .models import DisplayDevice

COOKIE_NAME = "famly_display"
COOKIE_MAX_AGE = 400 * 24 * 3600  # browsers cap cookies at 400 days; refreshed on every page load
SEEN_EVERY = timedelta(minutes=5)


def set_device_cookie(response, raw_token):
    response.set_cookie(
        COOKIE_NAME, raw_token, max_age=COOKIE_MAX_AGE, httponly=True, samesite="Lax",
        secure=getattr(settings, "SESSION_COOKIE_SECURE", False),
    )


def current_device(request):
    device = DisplayDevice.for_token(request.COOKIES.get(COOKIE_NAME))
    if device is not None:
        now = timezone.now()
        if device.last_seen_at is None or now - device.last_seen_at > SEEN_EVERY:
            DisplayDevice.objects.filter(pk=device.pk).update(last_seen_at=now)
            device.last_seen_at = now
    return device


def _go(request, url):
    """Navigate the whole screen, also from an HTMX poll or tap."""
    if request.headers.get("HX-Request"):
        response = HttpResponse(status=204)
        response["HX-Redirect"] = url
    else:
        response = redirect(url)
    return response


def device_required(view):
    """For display views: sets request.display_device and
    request.display_account, or sends the screen back to pairing (and clears
    its cookie) when its device was removed."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        device = current_device(request)
        if device is None:
            response = _go(request, reverse("display:pair"))
            if COOKIE_NAME in request.COOKIES:
                response.delete_cookie(COOKIE_NAME, samesite="Lax")
            return response
        account = device.account
        if not account.is_active or not account.has_family_access:
            if request.headers.get("HX-Request"):
                return _go(request, reverse("display:home"))
            return render(request, "display/unavailable.html", {"account": account})
        request.display_device = device
        request.display_account = account
        return view(request, *args, **kwargs)

    return wrapper
