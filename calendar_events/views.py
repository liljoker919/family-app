import logging
from datetime import date as dt_date, datetime, timedelta, timezone as dt_timezone

import requests
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils import timezone as tz
from django.utils.dateparse import parse_date, parse_datetime
from django.views.generic import CreateView, DeleteView, TemplateView, UpdateView

from core.mixins import AccountScopedMixin, AccountStampMixin, SubscriptionRequiredMixin

from .forms import CalendarEventForm, ExternalCalendarFeedForm
from .models import CalendarEvent, ExternalCalendarFeed, is_allowed_ical_host
from .members import apply_members
from . import series as series_ops
from .recurrence import describe, get_zone, occurrence_on, occurrences, to_wall, weekday_dates

logger = logging.getLogger(__name__)

_PROVIDER_COLORS = {
    ExternalCalendarFeed.PROVIDER_GOOGLE: "#10B981",
    ExternalCalendarFeed.PROVIDER_OUTLOOK: "#8B5CF6",
    ExternalCalendarFeed.PROVIDER_ICLOUD: "#0EA5E9",
    ExternalCalendarFeed.PROVIDER_YAHOO: "#7C3AED",
}


# ── External calendar source helper ──────────────────────────────────────────

def _fetch_ical_events(ical_url, provider, start_dt, end_dt):
    """Fetch and parse a single account's iCal feed URL (#338) — same
    mechanism for every provider (Google, Outlook, iCloud, Yahoo), since
    each exposes a plain iCal/ICS link per calendar with no OAuth required."""
    from icalendar import Calendar as ICalendar

    # Defense-in-depth: ExternalCalendarFeedForm already rejects non-provider
    # hosts at save time (#355) — this is the last line of defense against
    # SSRF regardless of how a URL ended up in the DB.
    if not is_allowed_ical_host(ical_url):
        logger.warning("Refused to fetch disallowed calendar host: %s", ical_url)
        return []

    resp = requests.get(ical_url, timeout=10)
    resp.raise_for_status()

    # Re-check the *final* URL post-redirect — a validated provider URL could
    # otherwise redirect to an internal address and bypass the check above.
    if not is_allowed_ical_host(resp.url):
        logger.warning("Refused calendar feed that redirected off-allowlist: %s -> %s", ical_url, resp.url)
        return []

    cal = ICalendar.from_ical(resp.content)
    events = []
    color = _PROVIDER_COLORS.get(provider, "#8B5CF6")

    for component in cal.walk():
        if component.name != "VEVENT":
            continue

        dtstart = component.get("DTSTART")
        dtend = component.get("DTEND")
        if dtstart is None:
            continue

        start_val = dtstart.dt
        end_val = dtend.dt if dtend else None
        all_day = isinstance(start_val, dt_date) and not isinstance(start_val, datetime)

        # Filter against the requested window using UTC-normalized comparison
        if start_dt or end_dt:
            if all_day:
                cmp_dt = datetime.combine(start_val, datetime.min.time()).replace(tzinfo=dt_timezone.utc)
            elif isinstance(start_val, datetime):
                cmp_dt = start_val if start_val.tzinfo else start_val.replace(tzinfo=dt_timezone.utc)
            else:
                continue
            if start_dt and cmp_dt < start_dt:
                continue
            if end_dt and cmp_dt >= end_dt:
                continue

        start_str = start_val.isoformat()
        end_str = end_val.isoformat() if end_val is not None else None

        payload = {
            "id": f"{provider}-{component.get('UID', '')}",
            "title": str(component.get("SUMMARY", "(No title)")),
            "start": start_str,
            "allDay": all_day,
            "color": color,
            "extendedProps": {
                "type": provider,
                "description": str(component.get("DESCRIPTION") or ""),
                "location": str(component.get("LOCATION") or ""),
            },
        }
        if end_str:
            payload["end"] = end_str
        events.append(payload)

    return events


# ── Views ─────────────────────────────────────────────────────────────────────

#427, #424 — short names used in the ?view= query param and, once switched
# to, remembered in localStorage; mapped here to the FullCalendar view they
# open. Agenda is the existing list view, just relabeled (#436).
VIEW_PARAM_MAP = {
    "month": "dayGridMonth",
    "week": "timeGridWeek",
    "day": "timeGridDay",
    "agenda": "listMonth",
}


class CalendarView(LoginRequiredMixin, SubscriptionRequiredMixin, TemplateView):
    template_name = "calendar_events/calendar.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from core.models import FamilyMember  # noqa: PLC0415

        context["members"] = FamilyMember.objects.filter(account=self.request.account)
        # Invalid or missing ?view= falls back to "" — the client then uses
        # the remembered view, or the phone/desktop default.
        context["requested_view"] = VIEW_PARAM_MAP.get(self.request.GET.get("view", ""), "")
        return context


def iter_manual_events(account, start_dt, end_dt):
    """Manual events in the window as (event, occurrence_date, start, end).

    One-off events yield occurrence_date=None. Repeating series (#424) yield
    one row per occurrence, expanded in the event's own timezone; with no
    bounded window there is nothing to enumerate, so a series then yields
    only its first occurrence."""
    base = CalendarEvent.objects.filter(account=account, event_type="manual").prefetch_related("members")

    singles = base.filter(recurrence="")
    if start_dt:
        singles = singles.filter(start__gte=start_dt)
    if end_dt:
        singles = singles.filter(start__lt=end_dt)
    rows = [(evt, None, evt.start, evt.end) for evt in singles]

    series_qs = base.exclude(recurrence="")
    if end_dt:
        series_qs = series_qs.filter(start__lt=end_dt)
    if start_dt:
        series_qs = series_qs.filter(Q(recurrence_until__isnull=True) | Q(recurrence_until__gte=start_dt.date() - timedelta(days=1)))
    for evt in series_qs:
        if start_dt and end_dt:
            rows.extend((evt, occ_date, start, end) for occ_date, start, end in occurrences(evt, start_dt, end_dt))
        else:
            rows.append((evt, to_wall(evt.start, get_zone(evt.timezone)).date(), evt.start, evt.end))

    rows.sort(key=lambda row: row[2])
    return rows


def collect_events(account, start_dt, end_dt):
    if not account:
        # account is nullable until a later migration makes it required —
        # filtering by account=None below would match legacy/orphaned rows.
        return []

    events = []

    # ── Manual CalendarEvents (including repeating series, #424) ───────────
    for evt, occurrence_date, start, end in iter_manual_events(account, start_dt, end_dt):
        zone = get_zone(evt.timezone)
        payload = {
            "id": f"manual-{evt.pk}-{occurrence_date.isoformat()}" if occurrence_date else f"manual-{evt.pk}",
            "title": evt.title,
            "allDay": evt.all_day,
            "color": "#3B82F6",
            "extendedProps": {
                "type": "manual",
                "notes": evt.notes,
                "pk": evt.pk,
            },
        }
        apply_members(payload, evt.members.all())
        if occurrence_date:
            payload["extendedProps"]["occurrence"] = occurrence_date.isoformat()
            payload["extendedProps"]["repeats"] = describe(evt)
        # Pass date-only strings for all-day events — FullCalendar infers allDay from the absence of a time component
        if evt.all_day:
            payload["start"] = to_wall(start, zone).date().isoformat()
            if end:
                payload["end"] = to_wall(end, zone).date().isoformat()
        else:
            payload["start"] = start.isoformat()
            if end:
                payload["end"] = end.isoformat()

        events.append(payload)

    # ── Vehicle Service Records (read live — no stored duplicates) ───────────
    try:
        from vehicles.models import VehicleService  # noqa: PLC0415

        svc_qs = VehicleService.objects.filter(vehicle__account=account).select_related("vehicle").order_by("date")
        if start_dt:
            svc_qs = svc_qs.filter(date__gte=start_dt.date())
        if end_dt:
            svc_qs = svc_qs.filter(date__lt=end_dt.date())

        for svc in svc_qs:
            events.append({
                "id": f"car-{svc.pk}",
                "title": f"{svc.get_service_type_display()} — {svc.vehicle}",
                "start": svc.date.isoformat(),
                "allDay": True,
                "color": "#F59E0B",
                "extendedProps": {
                    "type": "car",
                    "vehicle": str(svc.vehicle),
                    "vehiclePk": svc.vehicle.pk,
                    "serviceType": svc.get_service_type_display(),
                    "mileage": svc.mileage_at_service,
                    "provider": svc.provider or None,
                },
            })
    except Exception:
        logger.exception("Vehicle service calendar fetch failed")

    # ── Vacation windows ─────────────────────────────────────────────────────
    try:
        from vacations.models import Vacation  # noqa: PLC0415
        from django.urls import reverse  # noqa: PLC0415

        vac_qs = Vacation.objects.filter(account=account)
        if start_dt:
            vac_qs = vac_qs.filter(end_date__gte=start_dt.date())
        if end_dt:
            vac_qs = vac_qs.filter(start_date__lt=end_dt.date())

        for vac in vac_qs:
            events.append({
                "id": f"vacation-{vac.pk}",
                "title": f"✈ {vac.name}",
                "start": vac.start_date.isoformat(),
                "end": (vac.end_date + timedelta(days=1)).isoformat(),
                "allDay": True,
                "color": "#14B8A6",
                "url": reverse("vacations:vacation_detail", args=[vac.pk]),
                "extendedProps": {
                    "type": "vacation",
                    "destination": vac.destination,
                    "status": vac.get_status_display(),
                },
            })
    except Exception:
        logger.exception("Vacation calendar fetch failed")

    # ── Maintenance deadlines ────────────────────────────────────────────────
    try:
        from property.models import MaintenanceProject  # noqa: PLC0415

        maint_qs = MaintenanceProject.objects.filter(prop__account=account).select_related("prop").exclude(
            status__in=["completed", "on_hold"]
        ).exclude(due_date__isnull=True)
        if start_dt:
            maint_qs = maint_qs.filter(due_date__gte=start_dt.date())
        if end_dt:
            maint_qs = maint_qs.filter(due_date__lt=end_dt.date())

        for project in maint_qs:
            events.append({
                "id": f"maintenance-{project.pk}",
                "title": f"🔧 {project.title} — {project.prop}",
                "start": project.due_date.isoformat(),
                "allDay": True,
                "color": "#F59E0B",
                "extendedProps": {
                    "type": "maintenance",
                    "property": str(project.prop),
                    "category": project.get_category_display(),
                    "priority": project.get_priority_display(),
                    "status": project.get_status_display(),
                },
            })
    except Exception:
        logger.exception("Maintenance calendar fetch failed")

    # ── Family Tasks with due dates ─────────────────────────────────────────
    try:
        from tasks.models import FamilyTask  # noqa: PLC0415
        from django.urls import reverse as _reverse  # noqa: PLC0415

        task_qs = FamilyTask.objects.filter(account=account).exclude(
            status="COMPLETED"
        ).exclude(due_date__isnull=True).select_related("assigned_to", "assigned_member")
        if start_dt:
            task_qs = task_qs.filter(due_date__gte=start_dt.date())
        if end_dt:
            task_qs = task_qs.filter(due_date__lt=end_dt.date())

        for t in task_qs:
            events.append(apply_members({
                "id": f"task-{t.pk}",
                "title": f"📋 {t.title}",
                "start": t.due_date.isoformat(),
                "allDay": True,
                "color": "#3B82F6",
                "url": _reverse("tasks:task_detail", args=[t.pk]),
                "extendedProps": {
                    "type": "task",
                    "status": t.get_status_display(),
                    "priority": t.get_priority_display(),
                    "assignedTo": t.assignee_name or "Unassigned",
                },
            }, [t.assigned_member]))
    except Exception:
        logger.exception("Family tasks calendar fetch failed")

    # ── Course meeting blocks (weekly, via the shared repeat helper) ───────
    try:
        from school.models import Course  # noqa: PLC0415

        # Recurrence has to be expanded against a bounded window; skip
        # entirely if the caller didn't provide one (nothing to enumerate).
        if start_dt and end_dt:
            courses = Course.objects.filter(account=account).exclude(meeting_days=[]).select_related("student__member")
            for course in courses:
                for current in weekday_dates(course.meeting_days, start_dt.date(), end_dt.date()):
                    payload = {
                        "id": f"course-{course.pk}-{current.isoformat()}",
                        "title": f"📚 {course.name}",
                        "color": course.color,
                        "extendedProps": {
                            "type": "course",
                            "student": str(course.student),
                            "instructor": course.instructor,
                            "room": course.room,
                        },
                    }
                    # School items keep their course color; the member only
                    # drives the filter chips.
                    apply_members(payload, [course.student.member], recolor=False)
                    if course.start_time:
                        payload["start"] = datetime.combine(current, course.start_time).isoformat()
                        payload["end"] = datetime.combine(current, course.end_time or course.start_time).isoformat()
                        payload["allDay"] = False
                    else:
                        payload["start"] = current.isoformat()
                        payload["allDay"] = True
                    events.append(payload)
    except Exception:
        logger.exception("Course meeting block calendar fetch failed")

    # ── Assignment due dates ─────────────────────────────────────────────────
    try:
        from django.urls import reverse as _school_reverse  # noqa: PLC0415

        from school.models import Assignment  # noqa: PLC0415

        assignment_qs = Assignment.objects.filter(account=account).exclude(status="done").select_related("course", "student__member")
        if start_dt:
            assignment_qs = assignment_qs.filter(due_date__gte=start_dt.date())
        if end_dt:
            assignment_qs = assignment_qs.filter(due_date__lt=end_dt.date())

        for assignment in assignment_qs:
            events.append(apply_members({
                "id": f"assignment-{assignment.pk}",
                "title": f"🎓 {assignment.title}",
                "start": assignment.due_date.isoformat(),
                "allDay": True,
                "color": assignment.course.color,
                "url": _school_reverse("school:assignment_detail", args=[assignment.pk]),
                "extendedProps": {
                    "type": "assignment",
                    "course": assignment.course.name,
                    "student": str(assignment.student),
                    "assignmentType": assignment.get_type_display(),
                    "status": assignment.get_status_display(),
                },
            }, [assignment.student.member], recolor=False))
    except Exception:
        logger.exception("Assignment calendar fetch failed")

    # ── External calendar feeds (Google/Outlook iCal, live proxy) ───────────
    for feed in ExternalCalendarFeed.objects.filter(account=account).select_related("member"):
        try:
            events.extend(
                apply_members(payload, [feed.member])
                for payload in _fetch_ical_events(feed.ical_url, feed.provider, start_dt, end_dt)
            )
        except Exception as exc:
            # #341 — surfaced on /calendar/settings/, not just Sentry.
            logger.exception("External calendar fetch failed for feed %s", feed.pk)
            ExternalCalendarFeed.objects.filter(pk=feed.pk).update(
                last_checked_at=tz.now(), last_error=str(exc)[:500],
            )
        else:
            ExternalCalendarFeed.objects.filter(pk=feed.pk).update(
                last_checked_at=tz.now(), last_error="",
            )

    return events


@login_required
def calendar_json_view(request):
    def _parse(s):
        if not s:
            return None
        dt = parse_datetime(s.replace("Z", "+00:00"))
        if dt and tz.is_naive(dt):
            dt = tz.make_aware(dt)
        return dt

    account = request.account
    if not account or not account.has_family_access:
        return JsonResponse({"error": "Family plan required"}, status=403)

    start_dt = _parse(request.GET.get("start", ""))
    end_dt = _parse(request.GET.get("end", ""))

    events = collect_events(account, start_dt, end_dt)
    return JsonResponse(events, safe=False)


class EventCreateView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountStampMixin, CreateView):
    model = CalendarEvent
    form_class = CalendarEventForm
    template_name = "calendar_events/event_form.html"
    success_url = reverse_lazy("calendar_events:calendar")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["account"] = self.request.account
        return kwargs

    def get_initial(self):
        initial = super().get_initial()
        date_str = self.request.GET.get("date", "")
        if date_str:
            d = parse_date(date_str)
            if d:
                initial["start"] = d.strftime("%Y-%m-%dT09:00")
                initial["end"] = d.strftime("%Y-%m-%dT10:00")
        return initial


def _requested_occurrence(request, event):
    """(date, start, end) for the ?occurrence=YYYY-MM-DD a repeating event
    was opened with, or None if absent, malformed, or not an occurrence of
    this series."""
    if not event.is_recurring:
        return None
    occ_date = parse_date(request.GET.get("occurrence", "") or "")
    if not occ_date or occ_date.isoformat() in event.excluded_dates:
        return None
    found = occurrence_on(event, occ_date)
    return (occ_date, *found) if found else None


class EventUpdateView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountScopedMixin, UpdateView):
    model = CalendarEvent
    form_class = CalendarEventForm
    template_name = "calendar_events/event_form.html"
    success_url = reverse_lazy("calendar_events:calendar")

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        self.occurrence = _requested_occurrence(self.request, obj)
        return obj

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["occurrence"] = self.occurrence
        kwargs["account"] = self.request.account
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["occurrence"] = self.occurrence
        return context

    def form_valid(self, form):
        if self.occurrence is None:
            return super().form_valid(form)

        occ_date, occ_start, _ = self.occurrence
        # form.instance already carries the submitted values; act on the
        # series as stored.
        stored = CalendarEvent.objects.get(pk=self.object.pk)
        scope = form.cleaned_data["scope"]
        if scope == CalendarEventForm.SCOPE_ONE:
            series_ops.edit_one(stored, occ_date, form.cleaned_data)
        elif scope == CalendarEventForm.SCOPE_FOLLOWING:
            series_ops.edit_following(stored, occ_date, form.cleaned_data)
        else:
            series_ops.edit_all(stored, occ_date, occ_start, form.cleaned_data)
        return redirect(self.success_url)


class EventDeleteView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountScopedMixin, DeleteView):
    model = CalendarEvent
    template_name = "calendar_events/event_confirm_delete.html"
    success_url = reverse_lazy("calendar_events:calendar")

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        self.occurrence = _requested_occurrence(self.request, obj)
        return obj

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["occurrence"] = self.occurrence
        context["scope_choices"] = CalendarEventForm.SCOPE_CHOICES
        context["repeats"] = describe(self.object)
        return context

    def form_valid(self, form):
        if self.occurrence is None:
            return super().form_valid(form)

        occ_date = self.occurrence[0]
        scope = self.request.POST.get("scope", CalendarEventForm.SCOPE_ONE)
        if scope == CalendarEventForm.SCOPE_ALL:
            self.object.delete()
        elif scope == CalendarEventForm.SCOPE_FOLLOWING:
            series_ops.delete_following(self.object, occ_date)
        else:
            series_ops.delete_one(self.object, occ_date)
        return redirect(self.success_url)


class FeedSettingsView(LoginRequiredMixin, SubscriptionRequiredMixin, TemplateView):
    """List + add page for per-account Google/Outlook iCal feed URLs (#338).
    Family-tier only, same as the calendar itself."""

    template_name = "calendar_events/feed_settings.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["feeds"] = ExternalCalendarFeed.objects.filter(account=self.request.account)
        context["feeds"] = context["feeds"].select_related("member")
        context["form"] = ExternalCalendarFeedForm(account=self.request.account)
        return context


class FeedCreateView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountStampMixin, CreateView):
    """POST-only — the add form lives inline on the settings page itself."""

    model = ExternalCalendarFeed
    form_class = ExternalCalendarFeedForm
    http_method_names = ["post"]
    success_url = reverse_lazy("calendar_events:feed_settings")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["account"] = self.request.account
        return kwargs

    def form_invalid(self, form):
        # Simple redirect-with-error rather than a second template — the
        # settings page already re-renders an empty form either way.
        error = next(iter(form.errors.get("ical_url", [])), "Couldn't add that calendar feed.")
        messages.error(self.request, error)
        return redirect("calendar_events:feed_settings")


class FeedDeleteView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountScopedMixin, DeleteView):
    """POST-only — no separate confirmation page, just a delete button on
    the settings list itself."""

    model = ExternalCalendarFeed
    http_method_names = ["post"]
    success_url = reverse_lazy("calendar_events:feed_settings")

    def post(self, request, *args, **kwargs):
        return self.delete(request, *args, **kwargs)
