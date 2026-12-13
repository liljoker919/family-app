from datetime import date, timedelta

from django.urls import reverse
from django.utils import timezone

_PRIORITY_ORDER = {"urgent": 0, "high": 1, "medium": 2, "low": 3}


def _greeting(user):
    hour = timezone.localtime().hour
    if hour < 12:
        part = "morning"
    elif hour < 18:
        part = "afternoon"
    else:
        part = "evening"
    name = user.first_name or user.username
    return f"Good {part}, {name}"


def _attention_items(account):
    """Aggregates overdue/urgent/near-term deadlines across tasks, vehicles,
    and maintenance into one list, red items before amber (#325)."""
    from property.models import MaintenanceProject  # noqa: PLC0415
    from tasks.models import FamilyTask  # noqa: PLC0415
    from vehicles.models import Vehicle  # noqa: PLC0415

    today = date.today()
    red, amber = [], []

    open_tasks = FamilyTask.objects.filter(account=account).exclude(status="COMPLETED")
    for task in open_tasks.filter(due_date__lt=today):
        red.append({
            "text": f"“{task.title}” is overdue (was due {task.due_date})",
            "url": reverse("tasks:task_detail", args=[task.pk]),
        })
    for task in open_tasks.filter(priority="urgent").exclude(due_date__lt=today):
        red.append({
            "text": f"“{task.title}” is marked urgent",
            "url": reverse("tasks:task_detail", args=[task.pk]),
        })

    for vehicle in Vehicle.objects.filter(account=account):
        if vehicle.registration_status == "expired":
            red.append({
                "text": f"{vehicle}'s registration expired {vehicle.registration_expiry}",
                "url": reverse("vehicles:vehicle_detail", args=[vehicle.pk]),
            })
        elif vehicle.registration_status == "expiring_soon":
            amber.append({
                "text": f"{vehicle}'s registration expires {vehicle.registration_expiry}",
                "url": reverse("vehicles:vehicle_detail", args=[vehicle.pk]),
            })

    soon = today + timedelta(days=7)
    projects = (
        MaintenanceProject.objects.filter(prop__account=account, due_date__gte=today, due_date__lte=soon)
        .exclude(status__in=["completed", "on_hold"])
        .select_related("prop")
    )
    for project in projects:
        amber.append({
            "text": f"{project.title} ({project.prop}) is due {project.due_date}",
            "url": reverse("property:property_detail", args=[project.prop_id]),
        })

    return [{"level": "red", **item} for item in red] + [{"level": "amber", **item} for item in amber]


def events_for_days(account, first_day, days):
    """Every calendar item on `days` days from `first_day`, from the same
    collect_events() feed the full calendar page uses, so every source
    (manual, vehicle service, vacations, maintenance, tasks, external feeds)
    is represented. Sorted by day, all-day items first, then by time."""
    from calendar_events.views import collect_events  # noqa: PLC0415

    start_dt = timezone.make_aware(timezone.datetime.combine(first_day, timezone.datetime.min.time()))
    end_dt = start_dt + timedelta(days=days)
    last_day = first_day + timedelta(days=days - 1)

    events = []
    for evt in collect_events(account, start_dt, end_dt):
        start_str = evt["start"]
        is_all_day = evt.get("allDay", False)
        if is_all_day:
            evt_date = date.fromisoformat(start_str[:10])
            time_label = "All day"
            sort_time = None
        else:
            evt_dt = timezone.datetime.fromisoformat(start_str)
            if timezone.is_aware(evt_dt):
                evt_dt = timezone.localtime(evt_dt)
            evt_date = evt_dt.date()
            # %I:%M %p isn't portable to drop its leading zero (%-I is glibc-only,
            # missing on Windows) — strip it manually instead.
            time_label = evt_dt.strftime("%I:%M %p").lstrip("0")
            sort_time = evt_dt.time()

        if not first_day <= evt_date <= last_day:
            continue

        events.append({
            "date": evt_date,
            "time_label": time_label,
            "all_day": is_all_day,
            "sort_time": sort_time,
            "title": evt["title"],
            "color": evt.get("color", "#3B82F6"),
            "url": evt.get("url"),
        })

    events.sort(key=lambda e: (e["date"], e["sort_time"] is not None, e["sort_time"] or timezone.datetime.min.time()))
    return events


def _schedule_events(account):
    """Today & Tomorrow."""
    today = date.today()
    events = events_for_days(account, today, 2)
    for event in events:
        event["day"] = "Today" if event["date"] == today else "Tomorrow"
    return events


def _dinner_suggestion(account):
    """Today's actually-planned dinner (#370's MealPlan) if one exists,
    falling back to a random family-favorite recipe (or any recipe) exactly
    like before meal planning existed. Returns (recipe, is_planned)."""
    from cookbook.models import MealPlan, Recipe  # noqa: PLC0415

    plan = MealPlan.objects.filter(account=account, date=date.today(), meal_type="dinner").select_related("recipe").first()
    if plan is not None:
        return plan.recipe, True

    recipe = Recipe.objects.filter(account=account, is_family_favorite=True).order_by("?").first()
    if recipe is None:
        recipe = Recipe.objects.filter(account=account).order_by("?").first()
    return recipe, False


def _priority_tasks(account, limit=5):
    from tasks.models import FamilyTask  # noqa: PLC0415

    tasks = list(FamilyTask.objects.filter(account=account).exclude(status="COMPLETED").select_related("assigned_to", "assigned_member"))
    tasks.sort(key=lambda t: (_PRIORITY_ORDER.get(t.priority, 99), t.due_date or date.max))
    return tasks[:limit]


def _shopping_items(account, shopping_list=None, limit=5):
    """Context for the dashboard's list widget: a few unchecked items from
    `shopping_list` (default: the Groceries list), plus every list for the
    quick-add picker (#431)."""
    from shopping.models import ShoppingList  # noqa: PLC0415

    if not account:
        return {"shopping_items": [], "shopping_lists": [], "shopping_list": None}
    lists = list(ShoppingList.for_account(account))
    current = shopping_list or ShoppingList.default_for(account)
    items = current.items.filter(checked=False).order_by("category", "name")[:limit]
    return {"shopping_items": list(items), "shopping_lists": lists, "shopping_list": current}


def _vehicle_health(account):
    from vehicles.models import Vehicle  # noqa: PLC0415

    return list(Vehicle.objects.filter(account=account))


def _due_soon_assignments(account, per_student_limit=5):
    """Grouped by student (via the template's regroup, hence sorted by
    student name here) and, within each student, sorted by priority_score
    rather than raw due_date — the whole point of that score is to weigh
    exam/project urgency and estimated effort ahead of a plain date sort
    (#403)."""
    from school.models import Assignment  # noqa: PLC0415

    assignments = list(
        Assignment.objects.filter(account=account).exclude(status="done").select_related("course", "student")
    )

    by_student = {}
    for assignment in assignments:
        by_student.setdefault(assignment.student_id, []).append(assignment)

    result = []
    for items in by_student.values():
        items.sort(key=lambda a: a.priority_score)
        result.extend(items[:per_student_limit])

    result.sort(key=lambda a: (a.student.name, a.priority_score))
    return result


def _next_maintenance(account):
    from property.models import MaintenanceProject  # noqa: PLC0415

    return (
        MaintenanceProject.objects.filter(prop__account=account)
        .exclude(status__in=["completed", "on_hold"])
        .exclude(due_date__isnull=True)
        .select_related("prop")
        .order_by("due_date")
        .first()
    )


def _chores_today(account):
    """Today's chores and routines per member (#428, #429), for a read-only
    summary that links to the chart. Family plan only, like the modules."""
    from django.utils import timezone  # noqa: PLC0415

    from chores.chart import build_day  # noqa: PLC0415
    from chores.models import Routine, RoutineStepCompletion  # noqa: PLC0415

    if not account.has_family_access:
        return []
    today = timezone.localdate()
    now_period = Routine.period_at(timezone.localtime())
    rows = {}

    def row(member):
        return rows.setdefault(member.pk, {"member": member, "chores_done": 0, "chores_total": 0,
                                           "todo": [], "routines": []})

    for column in build_day(account, today):
        entry = row(column["member"])
        entry["chores_done"], entry["chores_total"] = column["done_count"], column["total"]
        entry["todo"] = [i["chore"] for i in column["items"] if not i["done"]]

    routines = [r for r in Routine.objects.filter(account=account, is_active=True)
                .select_related("member").prefetch_related("steps") if r.is_due_on(today)]
    done = set(RoutineStepCompletion.objects.filter(step__routine__in=routines, date=today)
               .values_list("step_id", flat=True))
    for routine in routines:
        steps = list(routine.steps.all())
        if not steps:
            continue
        done_count = sum(1 for s in steps if s.pk in done)
        row(routine.member)["routines"].append({
            "routine": routine, "done": done_count, "total": len(steps),
            "all_done": done_count == len(steps), "is_now": routine.time_of_day == now_period,
        })

    order = {key: i for i, (key, _) in enumerate(Routine.TIME_CHOICES)}
    result = sorted(rows.values(), key=lambda r: (r["member"].sort_order, r["member"].pk))
    for entry in result:
        entry["routines"].sort(key=lambda r: order[r["routine"].time_of_day])
        entry["all_done"] = (entry["chores_done"] == entry["chores_total"]
                             and all(r["all_done"] for r in entry["routines"]))
    return result


def build_dashboard_context(request):
    account = request.account
    context = {"greeting": _greeting(request.user), "today": date.today()}

    if not account:
        return context

    dinner_recipe, dinner_is_planned = _dinner_suggestion(account)
    context.update({
        "attention_items": _attention_items(account),
        "schedule_events": _schedule_events(account),
        "dinner_recipe": dinner_recipe,
        "dinner_is_planned": dinner_is_planned,
        "priority_tasks": _priority_tasks(account),
        "due_soon_assignments": _due_soon_assignments(account),
        "chores_today": _chores_today(account),
        **_shopping_items(account),
        "vehicles": _vehicle_health(account),
        "property_count": account.properties.count(),
        "next_maintenance": _next_maintenance(account),
    })
    return context
