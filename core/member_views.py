"""#426 — the Family page: everyone in the household, adults and kids, with
or without a login. Available on every tier (members are what later
features — colors, chores, assignment — hang off). Student-role logins never
reach these views: StudentAccessMiddleware's allowlist doesn't include them.
"""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from .forms import FamilyMemberForm
from .mixins import AccountScopedMixin, AccountStampMixin, get_scoped_object_or_404
from .models import FamilyMember, next_member_color


def delete_blocker(member):
    """Why `member` can't be removed from the Family page, or None."""
    if hasattr(member, "student"):
        return f"{member.name} has a School profile. Delete it from School first."
    if member.user_id:
        return f"{member.name} has their own login, so they can't be removed here."
    return None


class FamilyMemberListView(LoginRequiredMixin, AccountScopedMixin, ListView):
    model = FamilyMember
    template_name = "core/member_list.html"
    context_object_name = "members"

    def get_queryset(self):
        return super().get_queryset().select_related("user", "student")


class FamilyMemberCreateView(LoginRequiredMixin, AccountStampMixin, CreateView):
    model = FamilyMember
    form_class = FamilyMemberForm
    template_name = "core/member_form.html"
    success_url = reverse_lazy("core:member_list")

    def get_initial(self):
        initial = super().get_initial()
        if self.request.account:
            initial["color"] = next_member_color(self.request.account.pk)
        return initial

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, f"{self.object.name} added to your family.")
        return response


class FamilyMemberUpdateView(LoginRequiredMixin, AccountScopedMixin, UpdateView):
    model = FamilyMember
    form_class = FamilyMemberForm
    template_name = "core/member_form.html"
    success_url = reverse_lazy("core:member_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, f"{self.object.name} updated.")
        return response


class FamilyMemberDeleteView(LoginRequiredMixin, AccountScopedMixin, DeleteView):
    model = FamilyMember
    template_name = "core/member_confirm_delete.html"
    success_url = reverse_lazy("core:member_list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["blocker"] = delete_blocker(self.object)
        return context

    def form_valid(self, form):
        blocker = delete_blocker(self.object)
        if blocker:
            messages.error(self.request, blocker)
            return redirect("core:member_list")
        messages.success(self.request, f"{self.object.name} removed.")
        return super().form_valid(form)


class FamilyMemberMoveView(LoginRequiredMixin, View):
    """POST-only up/down reorder. Renumbers the family's members 1..n first
    so gaps or duplicate sort_orders can never make a move a no-op."""

    def post(self, request, pk, direction):
        if direction not in ("up", "down"):
            raise Http404
        member = get_scoped_object_or_404(FamilyMember, request.account, pk=pk)
        with transaction.atomic():
            members = list(FamilyMember.objects.select_for_update().filter(account=request.account))
            index = next(i for i, m in enumerate(members) if m.pk == member.pk)
            target = index - 1 if direction == "up" else index + 1
            if 0 <= target < len(members):
                members[index], members[target] = members[target], members[index]
            for position, m in enumerate(members, start=1):
                m.sort_order = position
            FamilyMember.objects.bulk_update(members, ["sort_order"])
        return redirect("core:member_list")
