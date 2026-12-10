from django.core.exceptions import ObjectDoesNotExist
from django.urls import reverse

from .content import WHATS_NEW, is_unseen, topic_for_view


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

    if WHATS_NEW:
        try:
            seen_id = user.profile.whats_new_seen_id
        except ObjectDoesNotExist:
            seen_id = None
        context["whats_new_unseen"] = is_unseen(WHATS_NEW[0], seen_id, user.date_joined.date())
    return context
