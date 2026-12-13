"""What each display panel shows (#432). Read-only builders; ticking lives
in views.py."""

import datetime

from django.utils import timezone

from chores.chart import build_day
from chores.models import Routine, RoutineStepCompletion, StarEntry
from cookbook.models import MealPlan
from core.dashboard_data import events_for_days
from shopping.models import ShoppingList

WEEK_DAYS = 7
MEAL_ORDER = {"breakfast": 0, "lunch": 1, "dinner": 2}


def _day_label(day, today):
    if day == today:
        return "Today"
    if day == today + datetime.timedelta(days=1):
        return "Tomorrow"
    return day.strftime("%A")


def schedule(account, today, days):
    """[{date, label, events}] for `days` days from today, empty days included."""
    events = events_for_days(account, today, days)
    out = []
    for i in range(days):
        day = today + datetime.timedelta(days=i)
        out.append({"date": day, "label": _day_label(day, today), "is_today": day == today,
                    "events": [e for e in events if e["date"] == day]})
    return out


def chore_columns(account, today):
    columns = build_day(account, today)
    balances = StarEntry.balances(account)
    for column in columns:
        column["stars"] = balances.get(column["member"].pk, 0)
    return columns


def routine_cards(account, today, period=None):
    """Today's routines with their steps; only `period`'s if given."""
    routines = [r for r in Routine.objects.filter(account=account, is_active=True)
                .select_related("member").prefetch_related("steps") if r.is_due_on(today)]
    if period:
        routines = [r for r in routines if r.time_of_day == period]
    done = set(RoutineStepCompletion.objects.filter(step__routine__in=routines, date=today)
               .values_list("step_id", flat=True))
    cards = []
    for routine in routines:
        steps = [{"step": s, "done": s.pk in done} for s in routine.steps.all()]
        if steps:
            cards.append(routine_card(routine, steps))
    return cards


def routine_card(routine, steps):
    done_count = sum(s["done"] for s in steps)
    return {"routine": routine, "steps": steps, "done": done_count, "total": len(steps),
            "all_done": done_count == len(steps)}


def meals(account, today, days=WEEK_DAYS):
    end = today + datetime.timedelta(days=days - 1)
    plans = list(MealPlan.objects.filter(account=account, date__gte=today, date__lte=end).select_related("recipe"))
    out = []
    for i in range(days):
        day = today + datetime.timedelta(days=i)
        todays = sorted((p for p in plans if p.date == day), key=lambda p: MEAL_ORDER.get(p.meal_type, 9))
        out.append({"date": day, "label": _day_label(day, today), "is_today": day == today, "plans": todays})
    return out


def lists(account, list_pk=None):
    all_lists = list(ShoppingList.for_account(account))
    current = next((sl for sl in all_lists if sl.pk == list_pk), None) or ShoppingList.default_for(account)
    items = list(current.items.order_by("checked", "category", "name"))
    return {"lists": all_lists, "current": current, "items": items}


def panel_context(panel, account, request):
    today = timezone.localdate()
    now_period = Routine.period_at(timezone.localtime())
    context = {"panel": panel, "today": today, "now_period": now_period,
               "period_label": dict(Routine.TIME_CHOICES)[now_period]}
    if panel == "today":
        dinner = MealPlan.objects.filter(account=account, date=today, meal_type="dinner") \
            .select_related("recipe").first()
        context.update(days=schedule(account, today, 2), routines=routine_cards(account, today, now_period),
                       dinner=dinner, columns=chore_columns(account, today))
    elif panel == "week":
        context.update(days=schedule(account, today, WEEK_DAYS))
    elif panel == "chores":
        context.update(columns=chore_columns(account, today), routines=routine_cards(account, today))
    elif panel == "lists":
        try:
            list_pk = int(request.GET.get("list") or 0)
        except ValueError:
            list_pk = 0
        context.update(lists(account, list_pk))
    elif panel == "meals":
        context.update(meal_days=meals(account, today))
    return context
