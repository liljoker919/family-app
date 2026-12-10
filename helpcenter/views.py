from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.views.generic import TemplateView

from core.models import FamilyAccount, UserProfile

from .content import TOPICS, WHATS_NEW, get_topic, is_unseen, latest_update_id


def _on_family_plan(request):
    account = request.account
    return bool(account) and account.tier == FamilyAccount.TIER_FAMILY


class HelpIndexView(LoginRequiredMixin, TemplateView):
    template_name = "help/index.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["topics"] = TOPICS
        context["recent_updates"] = WHATS_NEW[:3]
        context["on_family_plan"] = _on_family_plan(self.request)
        return context


class HelpTopicView(LoginRequiredMixin, TemplateView):
    template_name = "help/topic.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        topic = get_topic(kwargs["slug"])
        if topic is None:
            raise Http404("No such help topic")
        context["topic"] = topic
        context["topic_template"] = f"help/topics/{topic.slug}.html"
        context["topics"] = TOPICS
        context["updates"] = [u for u in WHATS_NEW if u.topic == topic.slug][:3]
        context["on_family_plan"] = _on_family_plan(self.request)
        return context


class WhatsNewView(LoginRequiredMixin, TemplateView):
    template_name = "help/whats_new.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile, _ = UserProfile.objects.get_or_create(user=self.request.user)
        # Mark the entries that were new to this user before recording the visit.
        joined = self.request.user.date_joined.date()
        context["updates"] = [(u, is_unseen(u, profile.whats_new_seen_id, joined)) for u in WHATS_NEW]
        latest = latest_update_id()
        if profile.whats_new_seen_id is None or profile.whats_new_seen_id < latest:
            profile.whats_new_seen_id = latest
            profile.save(update_fields=["whats_new_seen_id"])
        return context
