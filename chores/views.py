"""#428 — chore chart. Parents manage chores; kids see the whole family's
chart and tick off only their own (docs/KID_PERMISSIONS.md, #448)."""

import datetime

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, ListView, TemplateView, UpdateView

from core.mixins import AccountScopedMixin, AccountStampMixin, SubscriptionRequiredMixin
from core.models import FamilyMember
from core.permissions import can_manage, can_tick_for, is_kid

from .chart import build_day, build_week, week_start
from .forms import ChoreForm
from .models import Chore, ChoreCompletion


def _day_param(request, name="date"):
    return parse_date(request.GET.get(name) or "") or timezone.localdate()


def tick_allowed(request, member, day):
    """Nobody ticks future days. Kids tick only their own, and only today."""
    today = timezone.localdate()
    if day > today:
        return False
    if is_kid(request) and day != today:
        return False
    return can_tick_for(request, member)


class ParentOnlyMixin:
    """Kids never reach these (middleware allowlist), but don't rely on it alone."""

    def dispatch(self, request, *args, **kwargs):
        if not can_manage(request):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


def _annotate_ticks(request, items):
    for item in items:
        item["can_tick"] = tick_allowed(request, item["member"], item["date"])
    return items


class ChoreChartView(LoginRequiredMixin, SubscriptionRequiredMixin, TemplateView):
    template_name = "chores/chart.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        day = _day_param(self.request)
        columns = build_day(self.request.account, day)
        for column in columns:
            _annotate_ticks(self.request, column["items"])
        today = timezone.localdate()
        context.update(
            day=day, today=today, columns=columns,
            prev_day=day - datetime.timedelta(days=1), next_day=day + datetime.timedelta(days=1),
            can_manage=can_manage(self.request),
            has_chores=Chore.objects.filter(account=self.request.account).exists(),
        )
        return context


class ChoreWeekView(LoginRequiredMixin, SubscriptionRequiredMixin, TemplateView):
    template_name = "chores/week.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        start = week_start(_day_param(self.request, "start"))
        days, rows = build_week(self.request.account, start)
        for row in rows:
            _annotate_ticks(self.request, row["cells"])
        context.update(
            days=days, rows=rows, start=start, today=timezone.localdate(),
            prev_week=start - datetime.timedelta(days=7), next_week=start + datetime.timedelta(days=7),
            can_manage=can_manage(self.request),
        )
        return context


@require_POST
def toggle_chore(request, pk):
    """Tick or untick one chore for one member on one day."""
    if not request.user.is_authenticated or not request.account:
        raise Http404
    if not request.account.has_family_access:
        return redirect("core:upgrade_required")
    chore = get_object_or_404(Chore, pk=pk, account=request.account)
    member = get_object_or_404(FamilyMember, pk=request.POST.get("member"), account=request.account)
    day = parse_date(request.POST.get("date") or "")
    if day is None or not chore.assignees.filter(pk=member.pk).exists() or not chore.is_due_on(day):
        raise Http404
    if not tick_allowed(request, member, day):
        raise PermissionDenied("You can only tick off your own chores, for today.")

    done = request.POST.get("done") == "1"
    if done:
        ChoreCompletion.objects.get_or_create(
            chore=chore, member=member, date=day, defaults={"completed_by": request.user},
        )
    else:
        ChoreCompletion.objects.filter(chore=chore, member=member, date=day).delete()

    if request.headers.get("HX-Request"):
        if request.POST.get("size") == "cell":
            item = {"chore": chore, "member": member, "date": day, "done": done, "due": True, "can_tick": True}
            return render(request, "chores/_cell.html", {"item": item})
        column = next(c for c in build_day(request.account, day) if c["member"].pk == member.pk)
        _annotate_ticks(request, column["items"])
        return render(request, "chores/_column.html", {"column": column})
    back = request.POST.get("next") or reverse("chores:chart")
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}):
        back = reverse("chores:chart")
    return redirect(back)


class ChoreListView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, AccountScopedMixin, ListView):
    model = Chore
    template_name = "chores/chore_list.html"
    context_object_name = "chores"

    def get_queryset(self):
        return super().get_queryset().prefetch_related("assignees").order_by("-is_active", "title")


class _ChoreFormMixin:
    model = Chore
    form_class = ChoreForm
    template_name = "chores/chore_form.html"
    success_url = reverse_lazy("chores:manage")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["account"] = self.request.account
        return kwargs


class ChoreCreateView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, AccountStampMixin,
                      _ChoreFormMixin, CreateView):
    def get_initial(self):
        initial = super().get_initial()
        member = self.request.GET.get("member")
        if member:
            initial["assignees"] = [member]
        return initial


class ChoreUpdateView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, AccountScopedMixin,
                      _ChoreFormMixin, UpdateView):
    pass


class ChoreDeleteView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, AccountScopedMixin, DeleteView):
    model = Chore
    template_name = "chores/chore_confirm_delete.html"
    success_url = reverse_lazy("chores:manage")


class ChoreHistoryView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, TemplateView):
    """Who did what over the last 30 days."""

    template_name = "chores/history.html"
    DAYS = 30

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        since = timezone.localdate() - datetime.timedelta(days=self.DAYS - 1)
        completions = ChoreCompletion.objects.filter(chore__account=self.request.account, date__gte=since)
        totals = dict(completions.values_list("member").annotate(n=Count("id")).values_list("member", "n"))
        members = FamilyMember.objects.filter(account=self.request.account).order_by("sort_order", "id")
        context.update(
            days=self.DAYS,
            totals=[(m, totals.get(m.pk, 0)) for m in members if m.chores.exists() or totals.get(m.pk)],
            recent=completions.select_related("chore", "member", "completed_by")[:100],
        )
        return context
