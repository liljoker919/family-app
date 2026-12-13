from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from invitations.views import AcceptInvite

from core.views import RateLimitedLoginView, StyledPasswordChangeView, StyledPasswordResetConfirmView

urlpatterns = [
    path("admin/", admin.site.urls),
    # Rate-limited login, the app-styled password-change form, and the
    # email-sending reset-confirm view must come before the auth.urls
    # include so they win the name match.
    path("accounts/login/", RateLimitedLoginView.as_view(), name="login"),
    path("accounts/password_change/", StyledPasswordChangeView.as_view(), name="password_change"),
    path(
        "accounts/reset/<uidb64>/<token>/",
        StyledPasswordResetConfirmView.as_view(),
        name="password_reset_confirm",
    ),
    path("accounts/", include("django.contrib.auth.urls")),
    path("stripe/", include("djstripe.urls", namespace="djstripe")),
    # Only the accept-invite endpoint is wired — send-invite/send-json-invite
    # from invitations.urls are deliberately NOT included, since this app's
    # own rate-limited, tier-capped SendInviteView (core:send_invite) is the
    # only supported way to send an invitation.
    path(
        "invitations/",
        include(([path("accept-invite/<str:key>/", AcceptInvite.as_view(), name="accept-invite")], "invitations")),
    ),
    path("", include("core.urls")),
    path("vehicles/", include("vehicles.urls", namespace="vehicles")),
    path("property/", include("property.urls", namespace="property")),
    path("calendar/", include("calendar_events.urls", namespace="calendar_events")),
    path("vacations/", include("vacations.urls", namespace="vacations")),
    path("cookbook/", include("cookbook.urls", namespace="cookbook")),
    path("shopping/", include("shopping.urls", namespace="shopping")),
    path("tasks/", include("tasks.urls", namespace="tasks")),
    path("school/", include("school.urls", namespace="school")),
    path("chores/", include("chores.urls", namespace="chores")),
    path("display/", include("display.urls", namespace="display")),
    path("help/", include("helpcenter.urls", namespace="help")),
]

if settings.DEBUG:
    # Local-disk media (avatars, #313) has no webserver in front of it in
    # dev/CI — production serves it via S3 once configured, or needs the
    # webserver pointed at MEDIA_ROOT if still on local storage.
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
