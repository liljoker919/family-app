"""#424 — repeating events, built on dateutil.rrule.

Everything is expanded in *wall-clock* time in the event's own timezone and
only then made timezone-aware, so a weekly 9:00 AM event stays at 9:00 AM
local time on both sides of a DST change (expanding in UTC would drift it
by an hour twice a year).
"""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.rrule import DAILY, MONTHLY, WEEKLY, YEARLY, rrule
from dateutil.rrule import weekday as rrule_weekday
from django.conf import settings

WEEKDAY_CODES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_WEEKDAY_LABELS = {"mon": "Mon", "tue": "Tue", "wed": "Wed", "thu": "Thu", "fri": "Fri", "sat": "Sat", "sun": "Sun"}
_FREQ = {"daily": DAILY, "weekly": WEEKLY, "monthly": MONTHLY, "yearly": YEARLY}
_UNIT = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year"}


def get_zone(name):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return ZoneInfo(settings.TIME_ZONE)


def to_wall(dt, zone):
    """Aware datetime -> naive wall-clock datetime in `zone`."""
    return dt.astimezone(zone).replace(tzinfo=None)


def from_wall(naive, zone):
    return naive.replace(tzinfo=zone)


def build_rule(event, dtstart=None):
    """The dateutil rrule for a repeating CalendarEvent, in naive wall-clock
    time in the event's timezone."""
    zone = get_zone(event.timezone)
    kwargs = {
        "dtstart": dtstart or to_wall(event.start, zone),
        "interval": max(1, event.recurrence_interval or 1),
    }
    if event.recurrence == "weekly" and event.recurrence_weekdays:
        kwargs["byweekday"] = [rrule_weekday(WEEKDAY_CODES.index(c)) for c in event.recurrence_weekdays if c in WEEKDAY_CODES]
    if event.recurrence_until:
        kwargs["until"] = datetime.combine(event.recurrence_until, time.max)
    elif event.recurrence_count:
        kwargs["count"] = event.recurrence_count
    return rrule(_FREQ[event.recurrence], **kwargs)


def _wall_duration(event, zone):
    if not event.end:
        return None
    return to_wall(event.end, zone) - to_wall(event.start, zone)


def occurrences(event, window_start, window_end):
    """Occurrences of a repeating event overlapping [window_start,
    window_end), as (occurrence_date, start, end) with aware start/end
    (end is None when the event has none). Skips excluded_dates."""
    zone = get_zone(event.timezone)
    duration = _wall_duration(event, zone)
    rule = build_rule(event)
    after = to_wall(window_start, zone) - (duration or timedelta(0))
    before = to_wall(window_end, zone)
    excluded = set(event.excluded_dates or [])

    result = []
    for occ in rule.between(after, before, inc=True):
        if occ.date().isoformat() in excluded:
            continue
        start = from_wall(occ, zone)
        end = from_wall(occ + duration, zone) if duration is not None else None
        # Half-open overlap with the window; an event with no (or a zero)
        # duration counts as the instant it starts.
        if start >= window_end:
            continue
        if end is not None and end > start:
            if end <= window_start:
                continue
        elif start < window_start:
            continue
        result.append((occ.date(), start, end))
    return result


def occurrence_on(event, occurrence_date):
    """(start, end) of the occurrence on `occurrence_date`, or None if the
    series has no occurrence that day. Ignores excluded_dates."""
    zone = get_zone(event.timezone)
    duration = _wall_duration(event, zone)
    day_start = datetime.combine(occurrence_date, time.min)
    for occ in build_rule(event).between(day_start, day_start + timedelta(days=1), inc=True):
        if occ.date() == occurrence_date:
            start = from_wall(occ, zone)
            return start, (from_wall(occ + duration, zone) if duration is not None else None)
    return None


def count_before(event, occurrence_date):
    """How many occurrences the series generates before `occurrence_date`
    (excluded dates included, matching RFC 5545 COUNT semantics)."""
    cutoff = datetime.combine(occurrence_date, time.min)
    n = 0
    for occ in build_rule(event):
        if occ >= cutoff:
            break
        n += 1
    return n


def weekday_dates(codes, start_date, end_date):
    """Dates in [start_date, end_date) falling on the given weekday codes —
    used for course meeting blocks, which repeat weekly with no series
    start or end of their own."""
    days = [rrule_weekday(WEEKDAY_CODES.index(c)) for c in codes if c in WEEKDAY_CODES]
    if not days or start_date >= end_date:
        return []
    rule = rrule(WEEKLY, dtstart=datetime.combine(start_date, time.min), byweekday=days)
    return [d.date() for d in rule.between(datetime.combine(start_date, time.min), datetime.combine(end_date, time.min), inc=True) if d.date() < end_date]


def next_due_date(freq, interval, weekdays, anchor, until=None, after=None):
    """Date-only repeat (#425, recurring tasks): the first occurrence of the
    rule anchored on `anchor` that falls strictly after `after` (defaults to
    `anchor` itself), or None once the rule has passed `until`."""
    days = [rrule_weekday(WEEKDAY_CODES.index(c)) for c in (weekdays or []) if c in WEEKDAY_CODES]
    kwargs = {"dtstart": datetime.combine(anchor, time.min), "interval": max(1, interval or 1)}
    if freq == "weekly" and days:
        kwargs["byweekday"] = days
    if until:
        kwargs["until"] = datetime.combine(until, time.max)
    nxt = rrule(_FREQ[freq], **kwargs).after(datetime.combine(after or anchor, time.max))
    return nxt.date() if nxt else None


def describe(event):
    """Human-readable summary, e.g. "Every 2 weeks on Tue, Thu, until Jun 1, 2027".
    Works for anything with the recurrence_* fields (events and tasks)."""
    if not event.recurrence:
        return ""
    interval = max(1, event.recurrence_interval or 1)
    unit = _UNIT[event.recurrence]
    text = f"Every {unit}" if interval == 1 else f"Every {interval} {unit}s"
    if interval == 1 and event.recurrence == "daily":
        text = "Daily"
    if event.recurrence == "weekly" and event.recurrence_weekdays:
        ordered = [c for c in WEEKDAY_CODES if c in event.recurrence_weekdays]
        text += " on " + ", ".join(_WEEKDAY_LABELS[c] for c in ordered)
    if event.recurrence_until:
        text += f", until {event.recurrence_until:%b} {event.recurrence_until.day}, {event.recurrence_until.year}"
    elif getattr(event, "recurrence_count", None):
        text += f", {event.recurrence_count} times"
    return text
