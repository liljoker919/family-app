"""#428 — chore chart. Parents manage chores; kids see the whole family's
chart and tick off only their own (docs/KID_PERMISSIONS.md, #448)."""

import datetime

from decimal import Decimal, InvalidOperation

from django.contrib import messages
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
from core.permissions import can_manage, can_tick_for, is_kid, own_member

from .chart import build_day, build_week, week_start
from . import stars as star_rules
from .forms import ChoreForm, RewardForm
from .models import Chore, ChoreCompletion, Redemption, Reward, StarEntry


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
        balances = StarEntry.balances(self.request.account)
        for column in columns:
            _annotate_ticks(self.request, column["items"])
            column["stars"] = balances.get(column["member"].pk, 0)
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
        completion, created = ChoreCompletion.objects.get_or_create(
            chore=chore, member=member, date=day, defaults={"completed_by": request.user},
        )
        if created:
            star_rules.award_for_completion(completion, request.user)  # #430
    else:
        ChoreCompletion.objects.filter(chore=chore, member=member, date=day).delete()

    if request.headers.get("HX-Request"):
        if request.POST.get("size") == "cell":
            item = {"chore": chore, "member": member, "date": day, "done": done, "due": True, "can_tick": True}
            return render(request, "chores/_cell.html", {"item": item})
        column = next(c for c in build_day(request.account, day) if c["member"].pk == member.pk)
        _annotate_ticks(request, column["items"])
        column["stars"] = StarEntry.balance(member)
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


# ── Stars & rewards (#430) ────────────────────────────────────────────────


def _star_members(account):
    """Everyone who has chores or stars, kids first-class even with neither."""
    members = FamilyMember.objects.filter(account=account).order_by("sort_order", "id")
    with_stars = set(StarEntry.objects.filter(account=account).values_list("member_id", flat=True))
    with_chores = set(Chore.assignees.through.objects.filter(chore__account=account).values_list("familymember_id", flat=True))
    return [m for m in members if m.is_kid or m.pk in with_stars or m.pk in with_chores]


class StarsView(LoginRequiredMixin, SubscriptionRequiredMixin, TemplateView):
    template_name = "chores/stars.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        account = self.request.account
        balances = StarEntry.balances(account)
        pending = list(Redemption.objects.filter(account=account, status=Redemption.STATUS_PENDING)
                       .select_related("member"))
        mine = own_member(self.request)
        cards = []
        for member in _star_members(account):
            balance = balances.get(member.pk, 0)
            reserved = sum(r.cost for r in pending if r.member_id == member.pk)
            cards.append({
                "member": member, "balance": balance, "available": balance - reserved,
                "owed": star_rules.owed(member, balance),
                "can_request": can_manage(self.request) or (mine is not None and mine.pk == member.pk),
            })
        ledger = StarEntry.objects.filter(account=account).select_related("member", "created_by")
        if is_kid(self.request):
            ledger = ledger.filter(member=mine) if mine else ledger.none()
        context.update(
            cards=cards, pending=pending, can_manage=can_manage(self.request),
            rewards=Reward.objects.filter(account=account, is_active=True),
            all_rewards=Reward.objects.filter(account=account) if can_manage(self.request) else [],
            ledger=ledger[:30], allowance_per_star=account.allowance_per_star,
            recent_decisions=Redemption.objects.filter(account=account).exclude(status=Redemption.STATUS_PENDING)
            .select_related("member")[:10],
        )
        return context


def _family_member_or_404(request, pk):
    return get_object_or_404(FamilyMember, pk=pk, account=request.account)


def _star_view_guard(request, parents_only=False):
    if not request.user.is_authenticated or not request.account:
        raise Http404
    if not request.account.has_family_access:
        return redirect("core:upgrade_required")
    if parents_only and not can_manage(request):
        raise PermissionDenied
    return None


@require_POST
def request_reward(request, pk):
    """Kids ask for a reward with their own stars (a parent approves later);
    a parent redeeming for someone approves it on the spot."""
    if (blocked := _star_view_guard(request)) is not None:
        return blocked
    reward = get_object_or_404(Reward, pk=pk, account=request.account)
    member = _family_member_or_404(request, request.POST.get("member"))
    parent = can_manage(request)
    if not parent:
        mine = own_member(request)
        if mine is None or mine.pk != member.pk:
            raise PermissionDenied("You can only spend your own stars.")
    try:
        redemption = star_rules.request_reward(reward, member, request.user, approve_now=parent)
    except star_rules.StarError as exc:
        messages.error(request, str(exc))
    else:
        if redemption.status == Redemption.STATUS_APPROVED:
            messages.success(request, f"{member.name} got {reward.title} for {reward.cost} stars.")
        else:
            messages.success(request, f"Asked for {reward.title}. A parent will say yes or no.")
    return redirect("chores:stars")


@require_POST
def decide_redemption(request, pk):
    if (blocked := _star_view_guard(request, parents_only=True)) is not None:
        return blocked
    redemption = get_object_or_404(Redemption, pk=pk, account=request.account)
    try:
        if request.POST.get("decision") == "approve":
            star_rules.approve(redemption, request.user)
            messages.success(request, f"Approved {redemption.title} for {redemption.member.name}.")
        else:
            star_rules.deny(redemption, request.user)
            messages.info(request, f"Said no to {redemption.title} for {redemption.member.name}.")
    except star_rules.StarError as exc:
        messages.error(request, str(exc))
    return redirect("chores:stars")


@require_POST
def adjust_stars(request, member_pk):
    if (blocked := _star_view_guard(request, parents_only=True)) is not None:
        return blocked
    member = _family_member_or_404(request, member_pk)
    try:
        amount = int(request.POST.get("amount") or 0)
        star_rules.adjust(member, amount, request.POST.get("note", "").strip()[:200], request.user)
    except (ValueError, star_rules.StarError) as exc:
        messages.error(request, str(exc) if isinstance(exc, star_rules.StarError) else "Enter a whole number.")
    else:
        messages.success(request, f"{member.name}: {amount:+d} stars.")
    return redirect("chores:stars")


@require_POST
def pay_out(request, member_pk):
    if (blocked := _star_view_guard(request, parents_only=True)) is not None:
        return blocked
    member = _family_member_or_404(request, member_pk)
    try:
        entry = star_rules.pay_out(member, request.user)
    except star_rules.StarError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{member.name}: {entry.note} for {-entry.amount} stars.")
    return redirect("chores:stars")


@require_POST
def allowance_settings(request):
    if (blocked := _star_view_guard(request, parents_only=True)) is not None:
        return blocked
    raw = (request.POST.get("allowance_per_star") or "").strip().lstrip("$")
    account = request.account
    if not raw:
        account.allowance_per_star = None
    else:
        try:
            value = Decimal(raw)
        except InvalidOperation:
            value = None
        if value is None or value < 0 or value >= 1000:
            messages.error(request, "Enter an amount like 0.25.")
            return redirect("chores:stars")
        account.allowance_per_star = value.quantize(Decimal("0.01"))
    account.save(update_fields=["allowance_per_star"])
    messages.success(request, "Allowance updated.")
    return redirect("chores:stars")


class _RewardFormMixin:
    model = Reward
    form_class = RewardForm
    template_name = "chores/reward_form.html"
    success_url = reverse_lazy("chores:stars")


class RewardCreateView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, AccountStampMixin,
                       _RewardFormMixin, CreateView):
    pass


class RewardUpdateView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, AccountScopedMixin,
                       _RewardFormMixin, UpdateView):
    pass


class RewardDeleteView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, AccountScopedMixin, DeleteView):
    model = Reward
    template_name = "chores/reward_confirm_delete.html"
    success_url = reverse_lazy("chores:stars")


# ── Routines (#429) ───────────────────────────────────────────────────────

from .forms import RoutineForm  # noqa: E402
from .models import Routine, RoutineStep, RoutineStepCompletion  # noqa: E402


def _routine_card(request, routine, day, done_ids):
    steps = [{"step": s, "done": s.pk in done_ids} for s in routine.steps.all()]
    done_count = sum(1 for s in steps if s["done"])
    return {
        "routine": routine, "steps": steps, "done_count": done_count, "total": len(steps),
        "all_done": bool(steps) and done_count == len(steps),
        "can_tick": tick_allowed(request, routine.member, day),
    }


def _done_step_ids(routines, day):
    return set(RoutineStepCompletion.objects.filter(
        step__routine__in=routines, date=day).values_list("step_id", flat=True))


class RoutinesView(LoginRequiredMixin, SubscriptionRequiredMixin, TemplateView):
    """Today's routines, opened on the part of the day it is now."""

    template_name = "chores/routines.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        now_period = Routine.period_at(timezone.localtime())
        period = self.request.GET.get("period")
        if period not in dict(Routine.TIME_CHOICES):
            period = now_period
        routines = [r for r in Routine.objects.filter(account=self.request.account, is_active=True)
                    .select_related("member").prefetch_related("steps") if r.is_due_on(today)]
        done_ids = _done_step_ids(routines, today)
        counts = {key: 0 for key, _ in Routine.TIME_CHOICES}
        for r in routines:
            counts[r.time_of_day] += 1
        context.update(
            today=today, period=period, now_period=now_period,
            periods=[{"key": k, "label": label, "emoji": Routine.TIME_EMOJI[k], "count": counts[k]}
                     for k, label in Routine.TIME_CHOICES],
            cards=[_routine_card(self.request, r, today, done_ids) for r in routines if r.time_of_day == period],
            can_manage=can_manage(self.request),
            has_routines=Routine.objects.filter(account=self.request.account).exists(),
        )
        return context


@require_POST
def toggle_step(request, pk):
    """Tick or untick one routine step for today. Steps reset daily, so
    there's no other day to tick."""
    if not request.user.is_authenticated or not request.account:
        raise Http404
    if not request.account.has_family_access:
        return redirect("core:upgrade_required")
    step = get_object_or_404(RoutineStep.objects.select_related("routine__member"), pk=pk,
                             routine__account=request.account)
    routine = step.routine
    today = timezone.localdate()
    if not routine.is_due_on(today):
        raise Http404
    if not tick_allowed(request, routine.member, today):
        raise PermissionDenied("You can only tick off your own routine.")

    if request.POST.get("done") == "1":
        RoutineStepCompletion.objects.get_or_create(step=step, date=today, defaults={"completed_by": request.user})
    else:
        RoutineStepCompletion.objects.filter(step=step, date=today).delete()

    if request.headers.get("HX-Request"):
        card = _routine_card(request, routine, today, _done_step_ids([routine], today))
        card["just_finished"] = card["all_done"] and request.POST.get("done") == "1"
        return render(request, "chores/_routine.html", {"card": card})
    back = reverse("chores:routines") + f"?period={routine.time_of_day}"
    return redirect(back)


class RoutineListView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, AccountScopedMixin, ListView):
    model = Routine
    template_name = "chores/routine_list.html"
    context_object_name = "routines"

    def get_queryset(self):
        return super().get_queryset().select_related("member").prefetch_related("steps")


class _RoutineFormMixin:
    model = Routine
    form_class = RoutineForm
    template_name = "chores/routine_form.html"
    success_url = reverse_lazy("chores:routine_manage")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["account"] = self.request.account
        return kwargs


class RoutineCreateView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, AccountStampMixin,
                        _RoutineFormMixin, CreateView):
    def get_initial(self):
        initial = super().get_initial()
        if self.request.GET.get("when") in dict(Routine.TIME_CHOICES):
            initial["time_of_day"] = self.request.GET["when"]
        return initial


class RoutineUpdateView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, AccountScopedMixin,
                        _RoutineFormMixin, UpdateView):
    pass


class RoutineDeleteView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, AccountScopedMixin,
                        DeleteView):
    model = Routine
    template_name = "chores/routine_confirm_delete.html"
    success_url = reverse_lazy("chores:routine_manage")
