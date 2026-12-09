"""#424 — "this event / this and following / all events" for repeating series.

Each function takes the series as stored in the database (not a form-bound
instance, which already has unsaved form values applied) plus the
occurrence being acted on.
"""

from datetime import date, timedelta

from django.db import transaction

from .models import CalendarEvent
from .recurrence import count_before, get_zone, to_wall

# Fields an edit copies from the form onto an event.
_DETAIL_FIELDS = ["title", "notes", "all_day", "timezone"]
_RULE_FIELDS = ["recurrence", "recurrence_interval", "recurrence_weekdays", "recurrence_until", "recurrence_count"]


def _end_series_before(series, occurrence_date):
    """Truncate `series` so its last occurrence is the one before
    `occurrence_date`, and drop exclusions past the new end."""
    cutoff = occurrence_date.isoformat()
    series.recurrence_until = occurrence_date - timedelta(days=1)
    series.recurrence_count = None
    series.excluded_dates = [d for d in series.excluded_dates if d < cutoff]


def _copy_members(event, cleaned, source=None):
    """#427 — members come from the form when it posted them, else are
    carried over from `source` (the series being split)."""
    if "members" in cleaned:
        event.members.set(cleaned["members"])
    elif source is not None:
        event.members.set(source.members.all())


def is_first_occurrence(series, occurrence_date):
    return count_before(series, occurrence_date) == 0


@transaction.atomic
def edit_one(series, occurrence_date, cleaned):
    """Replace a single occurrence with a standalone, non-repeating event."""
    override = CalendarEvent(
        account=series.account,
        event_type=series.event_type,
        start=cleaned["start"],
        end=cleaned.get("end"),
        series=series,
        original_date=occurrence_date,
        **{f: cleaned[f] for f in _DETAIL_FIELDS},
    )
    override.save()
    _copy_members(override, cleaned, source=series)
    if occurrence_date.isoformat() not in series.excluded_dates:
        series.excluded_dates = [*series.excluded_dates, occurrence_date.isoformat()]
        series.save(update_fields=["excluded_dates"])
    return override


@transaction.atomic
def edit_following(series, occurrence_date, cleaned):
    """End the series before this occurrence and start a new series here
    with the edited details and rule."""
    if is_first_occurrence(series, occurrence_date):
        return edit_all(series, occurrence_date, None, cleaned)

    cutoff = occurrence_date.isoformat()
    count = cleaned.get("recurrence_count")
    if count and count == series.recurrence_count:
        # The form showed the series' original total; carry over only what's left.
        count = max(1, count - count_before(series, occurrence_date))

    new_series = CalendarEvent(
        account=series.account,
        event_type=series.event_type,
        start=cleaned["start"],
        end=cleaned.get("end"),
        excluded_dates=[d for d in series.excluded_dates if d >= cutoff],
        **{f: cleaned[f] for f in _DETAIL_FIELDS},
        **{f: cleaned[f] for f in _RULE_FIELDS if f != "recurrence_count"},
        recurrence_count=count,
    )
    new_series.save()
    _copy_members(new_series, cleaned, source=series)

    _end_series_before(series, occurrence_date)
    series.save()
    series.overrides.filter(original_date__gte=occurrence_date).update(series=new_series)
    return new_series


@transaction.atomic
def edit_all(series, occurrence_date, occurrence_start, cleaned):
    """Apply the edit to the whole series. A change to the occurrence's
    date/time shifts every occurrence by the same wall-clock amount."""
    old_zone = get_zone(series.timezone)
    new_zone = get_zone(cleaned["timezone"])
    old_occ_wall = to_wall(occurrence_start, old_zone) if occurrence_start else to_wall(series.start, old_zone)
    new_occ_wall = to_wall(cleaned["start"], new_zone)
    shift = new_occ_wall - old_occ_wall

    new_start_wall = to_wall(series.start, old_zone) + shift
    series.start = new_start_wall.replace(tzinfo=new_zone)
    if cleaned.get("end"):
        duration = to_wall(cleaned["end"], new_zone) - new_occ_wall
        series.end = (new_start_wall + duration).replace(tzinfo=new_zone)
    else:
        series.end = None

    day_shift = new_occ_wall.date() - old_occ_wall.date()
    if day_shift:
        series.excluded_dates = [(date.fromisoformat(d) + day_shift).isoformat() for d in series.excluded_dates]

    for f in _DETAIL_FIELDS + _RULE_FIELDS:
        setattr(series, f, cleaned[f])
    if not series.recurrence:
        series.excluded_dates = []
    series.save()
    _copy_members(series, cleaned)
    return series


def delete_one(series, occurrence_date):
    if occurrence_date.isoformat() not in series.excluded_dates:
        series.excluded_dates = [*series.excluded_dates, occurrence_date.isoformat()]
        series.save(update_fields=["excluded_dates"])


@transaction.atomic
def delete_following(series, occurrence_date):
    if is_first_occurrence(series, occurrence_date):
        series.delete()
        return
    series.overrides.filter(original_date__gte=occurrence_date).delete()
    _end_series_before(series, occurrence_date)
    series.save()
