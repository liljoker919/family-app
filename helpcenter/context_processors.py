from django.core.exceptions import ObjectDoesNotExist
from django.urls import reverse

from .content import latest_update_date, topic_for_view


def help_links(request):
    """#459 — the header "?" link for the current page and the sidebar's
    unseen-updates dot. Nothing for anonymous users or kid (student) logins,
    who can't reach the Help Center."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated or getattr(request, "membership_role", None) == "student":
        return {}

    context = {}
    match = getattr(request, "resolver_match", None)
    if match is not None:
        topic = topic_for_view(match.namespace, match.url_name)
        if topic is not None:
            context["help_topic"] = topic
            context["help_topic_url"] = reverse("help:topic", args=[topic.slug])

    latest = latest_update_date()
    if latest:
        try:
            profile = user.profile
        except ObjectDoesNotExist:
            profile = None
        seen = (profile.whats_new_seen_at if profile else None) or user.date_joined.date()
        context["whats_new_unseen"] = latest > seen
    return context

