import re
from urllib.parse import urlparse

from django.db import models

# #355 — the feed URL is fetched server-side (SSRF shape), so it's restricted
# to the actual calendar-provider hostnames this feature supports rather than
# accepting any URL. https-only, exact hostname match (not a suffix match, to
# avoid tricks like "calendar.google.com.evil.example").
ALLOWED_ICAL_HOSTS = {
    "calendar.google.com",
    "outlook.live.com",
    "outlook.office365.com",
    "outlook.office.com",
    "calendar.yahoo.com",  # #440
}
# #440 — iCloud serves published calendars from numbered partition hosts
# (p01-caldav.icloud.com ... p200+-caldav.icloud.com). Anchored full match,
# so "p01-caldav.icloud.com.evil.example" doesn't pass.
_ICLOUD_ICAL_HOST = re.compile(r"p\d{1,3}-caldav\.icloud\.com")


def normalize_ical_url(url):
    """iCloud (and some other apps) share calendars as webcal:// links,
    which are just https:// under another name — browsers and requests
    don't fetch webcal:// directly. Returns the https:// form."""
    url = (url or "").strip()
    for prefix in ("webcals://", "webcal://"):
        if url.lower().startswith(prefix):
            return "https://" + url[len(prefix):]
    return url


def is_allowed_ical_host(url):
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname
    return host in ALLOWED_ICAL_HOSTS or _ICLOUD_ICAL_HOST.fullmatch(host) is not None


class ExternalCalendarFeed(models.Model):
    """A per-account iCal feed URL (Google/Outlook "secret address in iCal
    format", an iCloud public calendar link, or a Yahoo ICS link — #440) to
    pull read-only events from — see #338. Unlike the
    original 7 root models, this one is new with no legacy single-tenant
    data to backfill, so account is required from the start rather than
    nullable."""

    PROVIDER_GOOGLE = "google"
    PROVIDER_OUTLOOK = "outlook"
    PROVIDER_ICLOUD = "icloud"
    PROVIDER_YAHOO = "yahoo"
    PROVIDER_CHOICES = [
        (PROVIDER_GOOGLE, "Google Calendar"),
        (PROVIDER_OUTLOOK, "Outlook"),
        (PROVIDER_ICLOUD, "iCloud (Apple Calendar)"),
        (PROVIDER_YAHOO, "Yahoo Calendar"),
    ]

    account = models.ForeignKey(
        "core.FamilyAccount",
        on_delete=models.CASCADE,
        related_name="calendar_feeds",
    )
    provider = models.CharField(max_length=10, choices=PROVIDER_CHOICES)
    ical_url = models.URLField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)
    # #341 — the sync itself runs server-side with no request/response the
    # user ever sees, so this is the only way a failure becomes visible to
    # them instead of just Sentry.
    last_checked_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=500, blank=True, default="")
    # #427 — whose calendar this is, so its events take that person's color
    # and follow their filter chip. Blank = the whole family's.
    member = models.ForeignKey(
        "core.FamilyMember",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="calendar_feeds",
    )

    def __str__(self):
        return f"{self.get_provider_display()} feed for {self.account}"


class CalendarEvent(models.Model):
    account = models.ForeignKey(
        "core.FamilyAccount",
        on_delete=models.CASCADE,
        related_name="calendar_events",
    )
    EVENT_TYPE_CHOICES = [
        ("manual", "Manual"),
        ("car", "Car"),
    ]

    title = models.CharField(max_length=200)
    notes = models.TextField(blank=True)
    event_type = models.CharField(max_length=20, choices=EVENT_TYPE_CHOICES, default="manual")
    start = models.DateTimeField()
    end = models.DateTimeField(null=True, blank=True)
    all_day = models.BooleanField(default=False)
    timezone = models.CharField(max_length=50, default="America/New_York")
    # #427 — who it's for; drives the event's color and the member filter
    # chips. Empty = everyone.
    members = models.ManyToManyField("core.FamilyMember", blank=True, related_name="calendar_events")
    # Infrastructure fields for linking to source records without duplicating data
    source_type = models.CharField(max_length=50, blank=True)
    source_id = models.PositiveIntegerField(null=True, blank=True)

    # ── Repeats (#424) ───────────────────────────────────────────────────────
    # Stored as structured fields rather than a raw RRULE string: they map
    # 1:1 onto dateutil.rrule (see calendar_events.recurrence) and are far
    # easier to validate and edit in a form. Occurrences are expanded at read
    # time in the event's own timezone, so a 9:00 AM event stays at 9:00 AM
    # local time across DST changes.
    RECURRENCE_NONE = ""
    RECURRENCE_DAILY = "daily"
    RECURRENCE_WEEKLY = "weekly"
    RECURRENCE_MONTHLY = "monthly"
    RECURRENCE_YEARLY = "yearly"
    RECURRENCE_CHOICES = [
        (RECURRENCE_NONE, "Does not repeat"),
        (RECURRENCE_DAILY, "Daily"),
        (RECURRENCE_WEEKLY, "Weekly"),
        (RECURRENCE_MONTHLY, "Monthly"),
        (RECURRENCE_YEARLY, "Yearly"),
    ]
    WEEKDAY_CHOICES = [
        ("mon", "Mon"),
        ("tue", "Tue"),
        ("wed", "Wed"),
        ("thu", "Thu"),
        ("fri", "Fri"),
        ("sat", "Sat"),
        ("sun", "Sun"),
    ]

    recurrence = models.CharField(max_length=10, choices=RECURRENCE_CHOICES, blank=True, default=RECURRENCE_NONE)
    recurrence_interval = models.PositiveSmallIntegerField(default=1)
    # Weekly only: which weekdays, as codes from WEEKDAY_CHOICES.
    recurrence_weekdays = models.JSONField(default=list, blank=True)
    # At most one of these two is set; neither means the series never ends.
    recurrence_until = models.DateField(null=True, blank=True)
    recurrence_count = models.PositiveSmallIntegerField(null=True, blank=True)
    # ISO dates (in the event's timezone) of occurrences skipped via
    # "delete this event" or replaced by a one-off edit.
    excluded_dates = models.JSONField(default=list, blank=True)

    # A one-off edit of a single occurrence ("this event" scope) is saved as
    # its own non-repeating event pointing back at its series. CASCADE so
    # deleting the whole series removes its edited occurrences too.
    series = models.ForeignKey(
        "self", on_delete=models.CASCADE, null=True, blank=True, related_name="overrides"
    )
    original_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["start"]

    def __str__(self):
        return f"{self.title} ({self.start.date()})"

    @property
    def is_recurring(self):
        return bool(self.recurrence)
