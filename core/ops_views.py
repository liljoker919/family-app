from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.views.generic import TemplateView

from .ops import build_ops_context


class OpsDashboardView(LoginRequiredMixin, UserPassesTestMixin, TemplateView):
    """#385 — staff-only business numbers. Non-staff get a 403, not a hint
    that the page exists via a redirect to the upgrade page or login."""

    template_name = "core/ops_dashboard.html"

    def handle_no_permission(self):
        # Signed out: the usual login redirect. Signed in but not staff: 403.
        if self.request.user.is_authenticated:
            self.raise_exception = True
        return super().handle_no_permission()

    def test_func(self):
        return self.request.user.is_staff

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(build_ops_context())
        return context
