from datetime import date as _date, datetime, timedelta, timezone as dt_timezone
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from core.models import FamilyAccount, FamilyMembership

from .models import CalendarEvent, ExternalCalendarFeed, is_allowed_ical_host
from .recurrence import describe, occurrences, weekday_dates
from .views import _fetch_ical_events, collect_events

User = get_user_model()

_ICS_PAYLOAD = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:test-event-1
SUMMARY:Test Event
DTSTART:20260801T090000Z
DTEND:20260801T100000Z
END:VEVENT
END:VCALENDAR
"""

_GOOGLE_URL = "https://calendar.google.com/calendar/ical/abc123/basic.ics"
_OUTLOOK_URL = "https://outlook.live.com/owa/calendar/abc123/calendar.ics"
_ICLOUD_WEBCAL = "webcal://p42-caldav.icloud.com/published/2/MTIzNDU2Nzg5MDEyMzQ1Ng"
_ICLOUD_URL = "https://p42-caldav.icloud.com/published/2/MTIzNDU2Nzg5MDEyMzQ1Ng"
_YAHOO_URL = "https://calendar.yahoo.com/someone/0123456789abcdef/ycal.ics?id=1234"


def _mock_response(url=_GOOGLE_URL):
    resp = Mock()
    resp.content = _ICS_PAYLOAD
    resp.raise_for_status = Mock()
    resp.url = url  # final URL post-redirect — checked again in _fetch_ical_events (#355)
    return resp


class IsAllowedIcalHostTestCase(TestCase):
    """#355 — the feed URL is fetched server-side (SSRF shape), so it's
    restricted to the actual calendar-provider hostnames this feature
    supports rather than accepting any URL."""

    def test_accepts_google_and_outlook(self):
        self.assertTrue(is_allowed_ical_host(_GOOGLE_URL))
        self.assertTrue(is_allowed_ical_host(_OUTLOOK_URL))
        self.assertTrue(is_allowed_ical_host("https://outlook.office365.com/owa/calendar/x/calendar.ics"))

    def test_accepts_icloud_partition_hosts_and_yahoo(self):
        """#440"""
        self.assertTrue(is_allowed_ical_host(_ICLOUD_URL))
        self.assertTrue(is_allowed_ical_host("https://p01-caldav.icloud.com/published/2/x"))
        self.assertTrue(is_allowed_ical_host("https://p180-caldav.icloud.com/published/2/x"))
        self.assertTrue(is_allowed_ical_host(_YAHOO_URL))

    def test_rejects_icloud_lookalikes(self):
        """#440 — only the numbered pNN-caldav partition hosts, matched in full."""
        self.assertFalse(is_allowed_ical_host("https://p42-caldav.icloud.com.evil.example/x"))
        self.assertFalse(is_allowed_ical_host("https://evil-p42-caldav.icloud.com/x"))
        self.assertFalse(is_allowed_ical_host("https://www.icloud.com/calendar/x"))
        self.assertFalse(is_allowed_ical_host("https://p1234-caldav.icloud.com/x"))
        self.assertFalse(is_allowed_ical_host(_ICLOUD_WEBCAL))  # must be normalized first

    def test_rejects_non_provider_host(self):
        self.assertFalse(is_allowed_ical_host("https://example.com/feed.ics"))

    def test_rejects_internal_and_metadata_hosts(self):
        self.assertFalse(is_allowed_ical_host("http://169.254.169.254/latest/meta-data/"))
        self.assertFalse(is_allowed_ical_host("http://localhost/feed.ics"))
        self.assertFalse(is_allowed_ical_host("http://127.0.0.1/feed.ics"))
        self.assertFalse(is_allowed_ical_host("http://10.0.0.5/feed.ics"))

    def test_rejects_lookalike_subdomain_trick(self):
        self.assertFalse(is_allowed_ical_host("https://calendar.google.com.evil.example/feed.ics"))

    def test_rejects_non_https_scheme(self):
        self.assertFalse(is_allowed_ical_host("http://calendar.google.com/calendar/ical/abc/basic.ics"))

    def test_rejects_malformed_url(self):
        self.assertFalse(is_allowed_ical_host("not a url"))
        self.assertFalse(is_allowed_ical_host(""))


class FetchIcalEventsTestCase(TestCase):
    """Unit coverage for the fetcher that replaced the old separate
    Google-API and Outlook-iCal implementations (#338)."""

    @patch("calendar_events.views.requests.get", return_value=_mock_response())
    def test_parses_events_with_provider_prefix_and_color(self, mock_get):
        events = _fetch_ical_events(_GOOGLE_URL, "google", None, None)
        mock_get.assert_called_once_with(_GOOGLE_URL, timeout=10)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["id"], "google-test-event-1")
        self.assertEqual(events[0]["title"], "Test Event")
        self.assertEqual(events[0]["color"], "#10B981")
        self.assertEqual(events[0]["extendedProps"]["type"], "google")

    @patch("calendar_events.views.requests.get", return_value=_mock_response(url=_OUTLOOK_URL))
    def test_outlook_provider_gets_its_own_color(self, mock_get):
        events = _fetch_ical_events(_OUTLOOK_URL, "outlook", None, None)
        self.assertEqual(events[0]["color"], "#8B5CF6")
        self.assertEqual(events[0]["id"], "outlook-test-event-1")

    def test_disallowed_host_never_reaches_requests_get(self):
        with patch("calendar_events.views.requests.get") as mock_get:
            events = _fetch_ical_events("https://example.com/feed.ics", "google", None, None)
        mock_get.assert_not_called()
        self.assertEqual(events, [])

    @patch("calendar_events.views.requests.get", return_value=_mock_response(url="https://internal.example/steal"))
    def test_redirect_off_allowlist_is_rejected_after_fetch(self, mock_get):
        # ical_url itself passes the pre-fetch check, but the response's
        # final (post-redirect) URL doesn't — must still be rejected.
        events = _fetch_ical_events(_GOOGLE_URL, "google", None, None)
        mock_get.assert_called_once()
        self.assertEqual(events, [])


class FetchIcloudFeedTestCase(TestCase):
    """#440 — an iCloud feed parses like any other and gets its own type/color."""

    @patch("calendar_events.views.requests.get")
    def test_icloud_events_parse(self, mock_get):
        mock_get.return_value = _mock_response(url=_ICLOUD_URL)
        events = _fetch_ical_events(_ICLOUD_URL, "icloud", None, None)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["extendedProps"]["type"], "icloud")
        self.assertEqual(events[0]["color"], "#0EA5E9")
        self.assertTrue(events[0]["id"].startswith("icloud-"))

    @patch("calendar_events.views.requests.get")
    def test_icloud_redirect_to_another_partition_is_allowed(self, mock_get):
        mock_get.return_value = _mock_response(url="https://p07-caldav.icloud.com/published/2/x")
        self.assertEqual(len(_fetch_ical_events(_ICLOUD_URL, "icloud", None, None)), 1)


class CollectEventsExternalFeedTestCase(TestCase):
    """The bug #338 actually fixes: external feeds must be per-account, not
    global — every tenant used to see the same (the app owner's) calendar."""

    def setUp(self):
        self.user_a = User.objects.create_user(username="feed_user_a", password="pass12345")
        self.account_a = FamilyAccount.objects.create(
            name="Feed Family A", slug="feed-family-a", owner=self.user_a, tier=FamilyAccount.TIER_FAMILY,
        )
        FamilyMembership.objects.create(account=self.account_a, user=self.user_a, role="owner")

        self.user_b = User.objects.create_user(username="feed_user_b", password="pass12345")
        self.account_b = FamilyAccount.objects.create(
            name="Feed Family B", slug="feed-family-b", owner=self.user_b, tier=FamilyAccount.TIER_FAMILY,
        )
        FamilyMembership.objects.create(account=self.account_b, user=self.user_b, role="owner")

        ExternalCalendarFeed.objects.create(
            account=self.account_a, provider="google", ical_url=_GOOGLE_URL,
        )

    @patch("calendar_events.views.requests.get", return_value=_mock_response())
    def test_only_the_owning_account_sees_its_feed(self, mock_get):
        events_a = collect_events(self.account_a, None, None)
        self.assertTrue(any(e["id"] == "google-test-event-1" for e in events_a))

        events_b = collect_events(self.account_b, None, None)
        self.assertFalse(any(e["id"] == "google-test-event-1" for e in events_b))
        mock_get.assert_called_once()  # only fetched for account_a, never for account_b

    def test_account_with_no_feeds_makes_no_http_calls(self):
        with patch("calendar_events.views.requests.get") as mock_get:
            collect_events(self.account_b, None, None)
            mock_get.assert_not_called()

    @patch("calendar_events.views.requests.get", return_value=_mock_response())
    def test_successful_fetch_clears_last_error_and_records_checked_at(self, mock_get):
        feed = ExternalCalendarFeed.objects.get(account=self.account_a)
        feed.last_error = "some stale error from before"
        feed.save(update_fields=["last_error"])

        collect_events(self.account_a, None, None)

        feed.refresh_from_db()
        self.assertEqual(feed.last_error, "")
        self.assertIsNotNone(feed.last_checked_at)

    def test_failed_fetch_records_last_error_without_crashing(self):
        feed = ExternalCalendarFeed.objects.get(account=self.account_a)
        self.assertEqual(feed.last_error, "")
        self.assertIsNone(feed.last_checked_at)

        with patch("calendar_events.views.requests.get", side_effect=Exception("HTTPError: 500 Server Error")):
            events = collect_events(self.account_a, None, None)  # must not raise

        self.assertEqual(events, [])
        feed.refresh_from_db()
        self.assertIn("500 Server Error", feed.last_error)
        self.assertIsNotNone(feed.last_checked_at)


class FeedSettingsViewTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="settings_user", password="pass12345")
        self.account = FamilyAccount.objects.create(
            name="Settings Family", slug="settings-family", owner=self.user, tier=FamilyAccount.TIER_FAMILY,
        )
        FamilyMembership.objects.create(account=self.account, user=self.user, role="owner")
        self.client.login(username="settings_user", password="pass12345")

    def test_get_shows_empty_state(self):
        response = self.client.get("/calendar/settings/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No calendar feeds connected yet")

    def test_get_shows_how_to_guide(self):
        response = self.client.get("/calendar/settings/")
        self.assertContains(response, "How do I find this?")
        self.assertContains(response, "Integrate calendar")
        self.assertContains(response, "Shared calendars")

    def test_shows_failed_sync_indicator(self):
        from django.utils import timezone as tz  # noqa: PLC0415

        ExternalCalendarFeed.objects.create(
            account=self.account, provider="google", ical_url=_GOOGLE_URL,
            last_checked_at=tz.now(), last_error="HTTPError: 500 Server Error",
        )
        response = self.client.get("/calendar/settings/")
        self.assertContains(response, "Last sync failed")
        self.assertContains(response, "HTTPError: 500 Server Error")

    def test_shows_synced_indicator_when_no_error(self):
        from django.utils import timezone as tz  # noqa: PLC0415

        ExternalCalendarFeed.objects.create(
            account=self.account, provider="google", ical_url=_GOOGLE_URL, last_checked_at=tz.now(),
        )
        response = self.client.get("/calendar/settings/")
        self.assertContains(response, "Synced")

    def test_post_creates_feed_scoped_to_own_account(self):
        response = self.client.post(
            "/calendar/settings/add/",
            {"provider": "outlook", "ical_url": _OUTLOOK_URL},
        )
        self.assertRedirects(response, "/calendar/settings/")
        feed = ExternalCalendarFeed.objects.get(ical_url=_OUTLOOK_URL)
        self.assertEqual(feed.account, self.account)
        self.assertEqual(feed.provider, "outlook")

    def test_post_icloud_webcal_link_is_saved_as_https(self):
        """#440 — iCloud shares webcal:// links; they're stored (and fetched) as https://."""
        response = self.client.post("/calendar/settings/add/", {"provider": "icloud", "ical_url": f"  {_ICLOUD_WEBCAL}  "})
        self.assertRedirects(response, "/calendar/settings/")
        feed = ExternalCalendarFeed.objects.get(account=self.account)
        self.assertEqual((feed.provider, feed.ical_url), ("icloud", _ICLOUD_URL))

    def test_post_yahoo_link(self):
        self.client.post("/calendar/settings/add/", {"provider": "yahoo", "ical_url": _YAHOO_URL})
        self.assertTrue(ExternalCalendarFeed.objects.filter(provider="yahoo", ical_url=_YAHOO_URL).exists())

    def test_post_webcal_to_disallowed_host_is_rejected(self):
        self.client.post("/calendar/settings/add/", {"provider": "icloud", "ical_url": "webcal://example.com/feed.ics"})
        self.assertFalse(ExternalCalendarFeed.objects.exists())

    def test_post_garbage_shows_friendly_error(self):
        response = self.client.post("/calendar/settings/add/", {"provider": "icloud", "ical_url": "not a link"}, follow=True)
        self.assertContains(response, "doesn&#x27;t look like a calendar link")
        self.assertFalse(ExternalCalendarFeed.objects.exists())

    def test_settings_page_lists_all_providers(self):
        response = self.client.get("/calendar/settings/")
        for label in ("Google Calendar", "Outlook", "iCloud (Apple Calendar)", "Yahoo Calendar"):
            self.assertContains(response, label)

    def test_post_disallowed_host_does_not_create_feed(self):
        response = self.client.post(
            "/calendar/settings/add/",
            {"provider": "google", "ical_url": "https://example.com/feed.ics"},
        )
        self.assertRedirects(response, "/calendar/settings/")
        self.assertFalse(ExternalCalendarFeed.objects.filter(ical_url="https://example.com/feed.ics").exists())

    def test_delete_removes_own_feed(self):
        feed = ExternalCalendarFeed.objects.create(
            account=self.account, provider="google", ical_url="https://example.com/gone.ics",
        )
        response = self.client.post(f"/calendar/settings/{feed.pk}/delete/")
        self.assertRedirects(response, "/calendar/settings/")
        self.assertFalse(ExternalCalendarFeed.objects.filter(pk=feed.pk).exists())

    def test_cannot_delete_another_accounts_feed(self):
        other_user = User.objects.create_user(username="other_settings_user", password="pass12345")
        other_account = FamilyAccount.objects.create(
            name="Other Settings Family", slug="other-settings-family", owner=other_user,
        )
        other_feed = ExternalCalendarFeed.objects.create(
            account=other_account, provider="google", ical_url="https://example.com/notyours.ics",
        )
        response = self.client.post(f"/calendar/settings/{other_feed.pk}/delete/")
        self.assertEqual(response.status_code, 404)
        self.assertTrue(ExternalCalendarFeed.objects.filter(pk=other_feed.pk).exists())

    def test_free_tier_redirects_to_upgrade(self):
        self.account.tier = FamilyAccount.TIER_FREE
        self.account.save(update_fields=["tier"])
        response = self.client.get("/calendar/settings/")
        self.assertRedirects(response, "/upgrade/")


class CollectEventsVehicleServiceCostTestCase(TestCase):
    """Cost is financial detail that shouldn't ride along on the calendar
    feed for any viewer — it stays on the vehicle's own service history
    page. Server-side omission, not just a UI hide, so it's never in the
    JSON payload regardless of who's asking."""

    def setUp(self):
        from vehicles.models import Vehicle, VehicleService  # noqa: PLC0415

        self.user = User.objects.create_user(username="cost_user", password="pass12345")
        self.account = FamilyAccount.objects.create(
            name="Cost Family", slug="cost-family", owner=self.user, tier=FamilyAccount.TIER_FAMILY,
        )
        FamilyMembership.objects.create(account=self.account, user=self.user, role="owner")

        vehicle = Vehicle.objects.create(
            account=self.account, year=2020, make="Honda", model="CR-V", vin="1HGCM82633A004888",
            color="Blue", license_plate="COST123", current_mileage=20000,
            registration_expiry=datetime(2027, 1, 1).date(),
        )
        VehicleService.objects.create(
            vehicle=vehicle, service_type="oil_change", date=datetime(2026, 6, 1).date(),
            mileage_at_service=20100, cost="89.99",
        )

    def test_cost_absent_from_vehicle_service_event_payload(self):
        events = collect_events(self.account, None, None)
        car_events = [e for e in events if e["extendedProps"]["type"] == "car"]
        self.assertEqual(len(car_events), 1)
        self.assertNotIn("cost", car_events[0]["extendedProps"])


class CollectEventsSchoolTestCase(TestCase):
    """#402 — course meeting blocks and assignment due dates must show up
    on the calendar as their own sources, same isolated try/except shape
    as the other five."""

    def setUp(self):
        from school.models import Assignment, Course, Student  # noqa: PLC0415

        self.user = User.objects.create_user(username="school_cal_user", password="pass12345")
        self.account = FamilyAccount.objects.create(
            name="School Cal Family", slug="school-cal-family", owner=self.user, tier=FamilyAccount.TIER_FAMILY,
        )
        FamilyMembership.objects.create(account=self.account, user=self.user, role="owner")

        self.student = Student.objects.create(account=self.account, name="Charlotte")
        self.course = Course.objects.create(
            account=self.account, student=self.student, name="AP Chemistry",
            color="#8B5CF6", instructor="Ms. Rivera", room="204",
        )
        self.Assignment = Assignment

        # A Monday within the current week, so a 1-day [monday, monday+1)
        # window reliably lines up with a "mon" meeting day.
        today = datetime.now(dt_timezone.utc).date()
        self.monday = today - timedelta(days=today.weekday())
        self.window_start = datetime.combine(self.monday, datetime.min.time()).replace(tzinfo=dt_timezone.utc)
        self.window_end = self.window_start + timedelta(days=1)

    def test_course_meeting_block_appears_on_matching_weekday(self):
        from datetime import time as dt_time  # noqa: PLC0415

        self.course.meeting_days = ["mon"]
        self.course.start_time = dt_time(9, 0)
        self.course.end_time = dt_time(9, 50)
        self.course.save()

        events = collect_events(self.account, self.window_start, self.window_end)
        course_events = [e for e in events if e["extendedProps"]["type"] == "course"]
        self.assertEqual(len(course_events), 1)
        self.assertEqual(course_events[0]["color"], "#8B5CF6")
        self.assertEqual(course_events[0]["extendedProps"]["room"], "204")
        self.assertFalse(course_events[0]["allDay"])

    def test_course_meeting_block_absent_on_non_matching_weekday(self):
        self.course.meeting_days = ["tue"]
        self.course.save()

        events = collect_events(self.account, self.window_start, self.window_end)
        self.assertFalse(any(e["extendedProps"]["type"] == "course" for e in events))

    def test_course_meeting_block_skipped_without_a_date_window(self):
        self.course.meeting_days = ["mon"]
        self.course.save()

        events = collect_events(self.account, None, None)
        self.assertFalse(any(e["extendedProps"]["type"] == "course" for e in events))

    def test_assignment_due_date_appears(self):
        self.Assignment.objects.create(
            account=self.account, course=self.course, student=self.student,
            title="Lab Report", due_date=self.monday,
        )

        events = collect_events(self.account, self.window_start, self.window_end)
        assignment_events = [e for e in events if e["extendedProps"]["type"] == "assignment"]
        self.assertEqual(len(assignment_events), 1)
        self.assertEqual(assignment_events[0]["title"], "🎓 Lab Report")
        self.assertEqual(assignment_events[0]["color"], "#8B5CF6")

    def test_done_assignment_excluded(self):
        self.Assignment.objects.create(
            account=self.account, course=self.course, student=self.student,
            title="Finished Homework", due_date=self.monday, status="done",
        )

        events = collect_events(self.account, self.window_start, self.window_end)
        self.assertFalse(any(e["extendedProps"]["type"] == "assignment" for e in events))


# ── #424 Repeating events ─────────────────────────────────────────────────────

_NY = ZoneInfo("America/New_York")


def _ny(y, m, d, h=0, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=_NY)


class _RecurringBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="rec_user", password="pass12345")
        self.account = FamilyAccount.objects.create(
            name="Rec Family", slug="rec-family", owner=self.user, tier=FamilyAccount.TIER_FAMILY,
        )
        FamilyMembership.objects.create(account=self.account, user=self.user, role="owner")
        self.client.login(username="rec_user", password="pass12345")

    def make(self, **kwargs):
        defaults = {
            "account": self.account,
            "title": "Soccer",
            "start": _ny(2026, 12, 1, 17),  # Tuesday
            "end": _ny(2026, 12, 1, 18),
            "timezone": "America/New_York",
            "recurrence": "weekly",
            "recurrence_weekdays": ["tue", "thu"],
        }
        defaults.update(kwargs)
        return CalendarEvent.objects.create(**defaults)

    def dates(self, event, start, end):
        return [d for d, _, _ in occurrences(event, start, end)]


class RecurrenceExpansionTestCase(_RecurringBase):
    def test_weekly_tue_thu_every_week_in_window(self):
        event = self.make()
        got = self.dates(event, _ny(2026, 12, 1), _ny(2026, 12, 16))
        self.assertEqual(got, [_date(2026, 12, d) for d in (1, 3, 8, 10, 15)])

    def test_stays_at_local_time_across_dst(self):
        event = self.make(start=_ny(2026, 10, 27, 9), end=_ny(2026, 10, 27, 10), recurrence_weekdays=["tue"])
        occ = occurrences(event, _ny(2026, 10, 26), _ny(2026, 11, 5))
        before, after = occ[0][1], occ[1][1]  # Oct 27 (EDT) and Nov 3 (EST)
        self.assertEqual((before.astimezone(_NY).hour, after.astimezone(_NY).hour), (9, 9))
        self.assertEqual(before.astimezone(dt_timezone.utc).hour, 13)
        self.assertEqual(after.astimezone(dt_timezone.utc).hour, 14)

    def test_excluded_date_is_skipped(self):
        event = self.make(excluded_dates=["2026-12-03"])
        self.assertNotIn(_date(2026, 12, 3), self.dates(event, _ny(2026, 12, 1), _ny(2026, 12, 9)))

    def test_until_and_count_bound_the_series(self):
        until = self.make(recurrence_until=_date(2026, 12, 8))
        self.assertEqual(self.dates(until, _ny(2026, 12, 1), _ny(2027, 1, 1))[-1], _date(2026, 12, 8))
        counted = self.make(recurrence_count=3)
        self.assertEqual(len(self.dates(counted, _ny(2026, 12, 1), _ny(2027, 1, 1))), 3)

    def test_interval_and_monthly(self):
        biweekly = self.make(recurrence_interval=2, recurrence_weekdays=["tue"])
        self.assertEqual(
            self.dates(biweekly, _ny(2026, 12, 1), _ny(2026, 12, 31)),
            [_date(2026, 12, 1), _date(2026, 12, 15), _date(2026, 12, 29)],
        )
        monthly = self.make(recurrence="monthly", recurrence_weekdays=[])
        self.assertEqual(
            self.dates(monthly, _ny(2026, 12, 1), _ny(2027, 3, 2)),
            [_date(2026, 12, 1), _date(2027, 1, 1), _date(2027, 2, 1), _date(2027, 3, 1)],
        )

    def test_occurrence_overlapping_window_start_is_included(self):
        event = self.make(recurrence="daily", recurrence_weekdays=[], start=_ny(2026, 12, 1, 23), end=_ny(2026, 12, 2, 1))
        self.assertIn(_date(2026, 12, 1), self.dates(event, _ny(2026, 12, 2), _ny(2026, 12, 3)))

    def test_describe(self):
        self.assertEqual(describe(self.make()), "Every week on Tue, Thu")
        self.assertEqual(
            describe(self.make(recurrence_interval=2, recurrence_until=_date(2027, 6, 1))),
            "Every 2 weeks on Tue, Thu, until Jun 1, 2027",
        )
        self.assertEqual(describe(self.make(recurrence="daily", recurrence_weekdays=[], recurrence_count=5)), "Daily, 5 times")

    def test_weekday_dates(self):
        self.assertEqual(
            weekday_dates(["mon", "wed"], _date(2026, 12, 7), _date(2026, 12, 14)),
            [_date(2026, 12, 7), _date(2026, 12, 9)],
        )


class RecurringCalendarFeedTestCase(_RecurringBase):
    def test_feed_has_one_entry_per_occurrence(self):
        event = self.make()
        events = collect_events(self.account, _ny(2026, 12, 1), _ny(2026, 12, 8))
        manual = [e for e in events if e["extendedProps"]["type"] == "manual"]
        self.assertEqual([e["id"] for e in manual], [f"manual-{event.pk}-2026-12-01", f"manual-{event.pk}-2026-12-03"])
        self.assertEqual(manual[1]["extendedProps"]["occurrence"], "2026-12-03")
        self.assertEqual(manual[1]["extendedProps"]["repeats"], "Every week on Tue, Thu")

    def test_one_off_events_unchanged(self):
        event = self.make(recurrence="", recurrence_weekdays=[])
        events = collect_events(self.account, _ny(2026, 12, 1), _ny(2026, 12, 8))
        self.assertEqual([e["id"] for e in events if e["extendedProps"]["type"] == "manual"], [f"manual-{event.pk}"])

    def test_series_started_before_window_appears(self):
        self.make(start=_ny(2026, 1, 6, 17), end=_ny(2026, 1, 6, 18))
        events = collect_events(self.account, _ny(2026, 12, 1), _ny(2026, 12, 8))
        self.assertEqual(len([e for e in events if e["extendedProps"]["type"] == "manual"]), 2)

    def test_dashboard_today_includes_occurrence(self):
        from core.dashboard_data import _schedule_events  # noqa: PLC0415
        from django.utils import timezone as dj_tz  # noqa: PLC0415

        today = dj_tz.localdate()
        start = datetime.combine(today - timedelta(days=14), datetime.min.time()).replace(hour=17, tzinfo=_NY)
        self.make(title="Daily walk", recurrence="daily", recurrence_weekdays=[], start=start, end=start + timedelta(hours=1))
        titles = [e["title"] for e in _schedule_events(self.account) if e["day"] == "Today"]
        self.assertIn("Daily walk", titles)


class EventFormRecurrenceTestCase(_RecurringBase):
    def _post(self, **overrides):
        data = {
            "title": "Piano", "notes": "", "start": "2026-12-01T09:00", "end": "2026-12-01T10:00",
            "timezone": "America/New_York", "recurrence": "weekly", "recurrence_interval": "1", "ends": "never",
        }
        data.update(overrides)
        return self.client.post("/calendar/event/add/", data)

    def test_weekly_without_weekdays_uses_start_weekday(self):
        self._post()
        self.assertEqual(CalendarEvent.objects.get(title="Piano").recurrence_weekdays, ["tue"])

    def test_time_is_read_in_the_events_timezone(self):
        self._post(timezone="America/Chicago", recurrence="")
        start = CalendarEvent.objects.get(title="Piano").start
        self.assertEqual(start.astimezone(ZoneInfo("America/Chicago")).hour, 9)
        self.assertEqual(start.astimezone(dt_timezone.utc).hour, 15)

    def test_rejects_unknown_timezone(self):
        response = self._post(timezone="Mars/Olympus")
        self.assertContains(response, "Enter a timezone like America/New_York.")

    def test_ends_on_requires_date_not_before_start(self):
        self.assertContains(self._post(ends="on"), "Pick the date the event stops repeating.")
        self.assertContains(self._post(ends="on", recurrence_until="2026-11-01"), "can&#x27;t be before the event starts")

    def test_ends_after_keeps_count_and_clears_until(self):
        self._post(ends="after", recurrence_count="4", recurrence_until="2027-01-01")
        event = CalendarEvent.objects.get(title="Piano")
        self.assertEqual((event.recurrence_count, event.recurrence_until), (4, None))

    def test_no_repeat_clears_rule(self):
        self._post(recurrence="", recurrence_weekdays=["mon"], ends="after", recurrence_count="4")
        event = CalendarEvent.objects.get(title="Piano")
        self.assertEqual((event.recurrence, event.recurrence_weekdays, event.recurrence_count), ("", [], None))

    def test_edit_form_shows_occurrence_and_scope(self):
        event = self.make()
        response = self.client.get(f"/calendar/event/{event.pk}/edit/?occurrence=2026-12-10")
        self.assertContains(response, "This event repeats. Apply changes to:")
        self.assertContains(response, 'value="2026-12-10T17:00"')

    def test_bogus_occurrence_falls_back_to_plain_edit(self):
        event = self.make()
        response = self.client.get(f"/calendar/event/{event.pk}/edit/?occurrence=2026-12-09")  # a Wednesday
        self.assertNotContains(response, "This event repeats")


class SeriesEditScopeTestCase(_RecurringBase):
    def _edit(self, event, occurrence, scope, **overrides):
        data = {
            "title": "Soccer", "notes": "", "start": f"{occurrence}T17:00", "end": f"{occurrence}T18:00",
            "timezone": "America/New_York", "recurrence": "weekly", "recurrence_interval": "1",
            "recurrence_weekdays": ["tue", "thu"], "ends": "never", "scope": scope,
        }
        data.update(overrides)
        return self.client.post(f"/calendar/event/{event.pk}/edit/?occurrence={occurrence}", data)

    def _titles_by_date(self):
        events = collect_events(self.account, _ny(2026, 12, 1), _ny(2026, 12, 16))
        return {e["start"][:10]: e["title"] for e in events if e["extendedProps"]["type"] == "manual"}

    def test_this_event_only(self):
        event = self.make()
        response = self._edit(event, "2026-12-08", "one", title="Soccer (moved)", start="2026-12-08T18:30", end="2026-12-08T19:30")
        self.assertRedirects(response, "/calendar/", fetch_redirect_response=False)
        event.refresh_from_db()
        self.assertEqual(event.excluded_dates, ["2026-12-08"])
        override = CalendarEvent.objects.get(series=event)
        self.assertEqual((override.title, override.recurrence, override.original_date), ("Soccer (moved)", "", _date(2026, 12, 8)))
        titles = self._titles_by_date()
        self.assertEqual(titles["2026-12-08"], "Soccer (moved)")
        self.assertEqual(titles["2026-12-10"], "Soccer")

    def test_this_and_following(self):
        event = self.make()
        self._edit(event, "2026-12-08", "following", title="Soccer (winter)")
        event.refresh_from_db()
        self.assertEqual(event.recurrence_until, _date(2026, 12, 7))
        titles = self._titles_by_date()
        self.assertEqual(titles["2026-12-03"], "Soccer")
        self.assertEqual(titles["2026-12-08"], "Soccer (winter)")
        self.assertEqual(titles["2026-12-15"], "Soccer (winter)")

    def test_this_and_following_carries_remaining_count(self):
        event = self.make(recurrence_count=6)  # Dec 1, 3, 8, 10, 15, 17
        self._edit(event, "2026-12-08", "following", ends="after", recurrence_count="6", title="Later")
        new_series = CalendarEvent.objects.exclude(pk=event.pk).get()
        self.assertEqual(new_series.recurrence_count, 4)

    def test_all_events_shifts_every_occurrence(self):
        event = self.make(excluded_dates=["2026-12-10"])
        self._edit(event, "2026-12-08", "all", title="Soccer!", start="2026-12-08T18:30", end="2026-12-08T19:30")
        event.refresh_from_db()
        self.assertEqual(event.title, "Soccer!")
        self.assertEqual(event.start.astimezone(_NY), _ny(2026, 12, 1, 18, 30))
        self.assertEqual(event.excluded_dates, ["2026-12-10"])
        self.assertNotIn("2026-12-10", self._titles_by_date())

    def test_edit_following_on_first_occurrence_edits_all(self):
        event = self.make()
        self._edit(event, "2026-12-01", "following", title="Renamed")
        self.assertEqual(CalendarEvent.objects.count(), 1)
        event.refresh_from_db()
        self.assertEqual((event.title, event.recurrence_until), ("Renamed", None))


class SeriesDeleteScopeTestCase(_RecurringBase):
    def _delete(self, event, occurrence, scope):
        return self.client.post(f"/calendar/event/{event.pk}/delete/?occurrence={occurrence}", {"scope": scope})

    def test_confirm_page_offers_scopes(self):
        event = self.make()
        response = self.client.get(f"/calendar/event/{event.pk}/delete/?occurrence=2026-12-08")
        self.assertContains(response, "This and following events")
        self.assertContains(response, "Every week on Tue, Thu")

    def test_delete_this_event(self):
        event = self.make()
        self._delete(event, "2026-12-08", "one")
        event.refresh_from_db()
        self.assertEqual(event.excluded_dates, ["2026-12-08"])

    def test_delete_following(self):
        event = self.make()
        CalendarEvent.objects.create(
            account=self.account, title="moved", start=_ny(2026, 12, 15, 19), series=event, original_date=_date(2026, 12, 15),
        )
        self._delete(event, "2026-12-08", "following")
        event.refresh_from_db()
        self.assertEqual(event.recurrence_until, _date(2026, 12, 7))
        self.assertFalse(CalendarEvent.objects.filter(title="moved").exists())

    def test_delete_following_from_first_deletes_series(self):
        event = self.make()
        self._delete(event, "2026-12-01", "following")
        self.assertFalse(CalendarEvent.objects.filter(pk=event.pk).exists())

    def test_delete_all_removes_overrides(self):
        event = self.make()
        CalendarEvent.objects.create(account=self.account, title="moved", start=_ny(2026, 12, 9, 19), series=event, original_date=_date(2026, 12, 8))
        self._delete(event, "2026-12-08", "all")
        self.assertEqual(CalendarEvent.objects.count(), 0)

    def test_other_family_cannot_delete(self):
        event = self.make()
        other = User.objects.create_user(username="rec_other", password="pass12345")
        other_account = FamilyAccount.objects.create(name="O", slug="rec-other", owner=other, tier=FamilyAccount.TIER_FAMILY)
        FamilyMembership.objects.create(account=other_account, user=other, role="owner")
        self.client.login(username="rec_other", password="pass12345")
        self.assertEqual(self._delete(event, "2026-12-08", "all").status_code, 404)
        self.assertTrue(CalendarEvent.objects.filter(pk=event.pk).exists())


class WeeklyDigestEventsTestCase(_RecurringBase):
    def test_digest_lists_this_weeks_occurrences(self):
        from django.core import mail  # noqa: PLC0415
        from django.core.management import call_command  # noqa: PLC0415
        from django.utils import timezone as dj_tz  # noqa: PLC0415

        self.user.email = "rec@example.com"
        self.user.save()
        start = dj_tz.now().astimezone(_NY).replace(hour=18, minute=0, second=0, microsecond=0) - timedelta(days=30)
        self.make(title="Family dinner", recurrence="daily", recurrence_weekdays=[], start=start, end=start + timedelta(hours=1))

        call_command("send_weekly_digest")

        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Your week ahead with Hey Famly")
        body = mail.outbox[0].body
        self.assertIn("Coming up this week:", body)
        self.assertGreaterEqual(body.count("Family dinner"), 6)
        self.assertIn("6:00 PM", body)


class MemberColorsTestCase(_RecurringBase):
    """#427 — events carry their members, are colored by member, and the
    calendar page renders a filter chip per member."""

    def setUp(self):
        super().setUp()
        from core.models import FamilyMember  # noqa: PLC0415

        self.parent = FamilyMember.objects.get(account=self.account, user=self.user)
        self.kid = FamilyMember.objects.create(account=self.account, name="Maya", is_kid=True, color="#EC4899")
        self.window = (_ny(2026, 12, 1), _ny(2026, 12, 16))

    def _manual(self):
        return [e for e in collect_events(self.account, *self.window) if e["extendedProps"]["type"] == "manual"]

    def test_single_member_event_takes_their_color(self):
        event = self.make(recurrence="", recurrence_weekdays=[])
        event.members.set([self.kid])
        (payload,) = self._manual()
        self.assertEqual(payload["color"], "#EC4899")
        self.assertEqual(payload["extendedProps"]["memberIds"], [self.kid.pk])
        self.assertEqual(payload["extendedProps"]["memberNames"], ["Maya"])

    def test_shared_event_is_neutral_with_every_members_color(self):
        from .members import SHARED_COLOR  # noqa: PLC0415

        event = self.make(recurrence="", recurrence_weekdays=[])
        event.members.set([self.parent, self.kid])
        (payload,) = self._manual()
        self.assertEqual(payload["color"], SHARED_COLOR)
        self.assertCountEqual(payload["extendedProps"]["memberColors"], [self.parent.color, "#EC4899"])

    def test_family_wide_event_keeps_default_color(self):
        self.make(recurrence="", recurrence_weekdays=[])
        (payload,) = self._manual()
        self.assertEqual(payload["color"], "#3B82F6")
        self.assertEqual(payload["extendedProps"]["memberIds"], [])

    def test_repeating_event_occurrences_all_carry_members(self):
        event = self.make()
        event.members.set([self.kid])
        payloads = self._manual()
        self.assertEqual(len(payloads), 5)
        self.assertTrue(all(p["extendedProps"]["memberIds"] == [self.kid.pk] for p in payloads))

    def test_task_colored_by_assignee(self):
        from tasks.models import FamilyTask  # noqa: PLC0415

        FamilyTask.objects.create(account=self.account, title="Feed fish", due_date=_date(2026, 12, 3), assigned_member=self.kid)
        (task,) = [e for e in collect_events(self.account, *self.window) if e["extendedProps"]["type"] == "task"]
        self.assertEqual(task["color"], "#EC4899")
        self.assertEqual(task["extendedProps"]["memberIds"], [self.kid.pk])

    def test_school_items_keep_course_color_but_filter_by_student(self):
        from school.models import Assignment, Course, Student  # noqa: PLC0415

        student = Student.objects.create(account=self.account, name="Leo")
        course = Course.objects.create(account=self.account, student=student, name="Math", color="#8B5CF6")
        Assignment.objects.create(account=self.account, course=course, student=student, title="Ch 4", due_date=_date(2026, 12, 3))
        (item,) = [e for e in collect_events(self.account, *self.window) if e["extendedProps"]["type"] == "assignment"]
        self.assertEqual(item["color"], "#8B5CF6")
        self.assertEqual(item["extendedProps"]["memberIds"], [student.member.pk])

    @patch("calendar_events.views.requests.get", return_value=_mock_response())
    def test_feed_mapped_to_member_takes_their_color(self, _get):
        ExternalCalendarFeed.objects.create(account=self.account, provider="google", ical_url=_GOOGLE_URL, member=self.kid)
        (feed_event,) = [e for e in collect_events(self.account, None, None) if e["extendedProps"]["type"] == "google"]
        self.assertEqual(feed_event["color"], "#EC4899")
        self.assertEqual(feed_event["extendedProps"]["memberIds"], [self.kid.pk])

    @patch("calendar_events.views.requests.get", return_value=_mock_response())
    def test_unmapped_feed_keeps_provider_color(self, _get):
        ExternalCalendarFeed.objects.create(account=self.account, provider="google", ical_url=_GOOGLE_URL)
        (feed_event,) = [e for e in collect_events(self.account, None, None) if e["extendedProps"]["type"] == "google"]
        self.assertEqual(feed_event["extendedProps"]["memberIds"], [])
        self.assertNotEqual(feed_event["color"], "#EC4899")

    def test_create_event_with_members(self):
        response = self.client.post("/calendar/event/add/", {
            "title": "Dentist", "start": "2026-12-03T10:00", "end": "2026-12-03T11:00",
            "timezone": "America/New_York", "recurrence": "", "ends": "never", "members": [self.kid.pk],
        })
        self.assertRedirects(response, "/calendar/", fetch_redirect_response=False)
        self.assertEqual(list(CalendarEvent.objects.get(title="Dentist").members.all()), [self.kid])

    def test_event_form_offers_only_this_familys_members(self):
        from core.models import FamilyMember  # noqa: PLC0415

        other_user = User.objects.create_user(username="mc_other", password="x")
        other = FamilyAccount.objects.create(name="O", slug="mc-other", owner=other_user, tier=FamilyAccount.TIER_FAMILY)
        stranger = FamilyMember.objects.create(account=other, name="Stranger")
        response = self.client.post("/calendar/event/add/", {
            "title": "Sneaky", "start": "2026-12-03T10:00", "timezone": "America/New_York",
            "recurrence": "", "ends": "never", "members": [stranger.pk],
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("members", response.context["form"].errors)
        self.assertFalse(CalendarEvent.objects.filter(title="Sneaky").exists())

    def test_edit_one_occurrence_keeps_series_members_unless_changed(self):
        event = self.make()
        event.members.set([self.kid])
        base = {
            "title": "Soccer", "start": "2026-12-08T17:00", "end": "2026-12-08T18:00",
            "timezone": "America/New_York", "recurrence": "weekly", "recurrence_interval": "1",
            "recurrence_weekdays": ["tue", "thu"], "ends": "never", "scope": "one",
        }
        self.client.post(f"/calendar/event/{event.pk}/edit/?occurrence=2026-12-08", {**base, "members": [self.parent.pk]})
        override = CalendarEvent.objects.get(series=event)
        self.assertEqual(list(override.members.all()), [self.parent])
        self.assertEqual(list(event.members.all()), [self.kid])

    def test_edit_all_and_following_apply_members(self):
        event = self.make()
        base = {
            "title": "Soccer", "start": "2026-12-08T17:00", "end": "2026-12-08T18:00",
            "timezone": "America/New_York", "recurrence": "weekly", "recurrence_interval": "1",
            "recurrence_weekdays": ["tue", "thu"], "ends": "never",
        }
        self.client.post(f"/calendar/event/{event.pk}/edit/?occurrence=2026-12-08", {**base, "scope": "following", "members": [self.kid.pk]})
        new_series = CalendarEvent.objects.exclude(pk=event.pk).get(recurrence="weekly")
        self.assertEqual(list(new_series.members.all()), [self.kid])
        self.assertEqual(list(event.members.all()), [])
        self.client.post(f"/calendar/event/{event.pk}/edit/?occurrence=2026-12-01",
                         {**base, "start": "2026-12-01T17:00", "end": "2026-12-01T18:00", "scope": "all", "members": [self.parent.pk]})
        self.assertEqual(list(event.members.all()), [self.parent])

    def test_calendar_page_renders_member_chips(self):
        response = self.client.get("/calendar/")
        self.assertContains(response, f'data-member-filter="{self.kid.pk}"')
        self.assertContains(response, f'data-member-filter="{self.parent.pk}"')
        self.assertContains(response, 'data-member-filter="everyone"')
        self.assertContains(response, f"famly.calendar.hiddenMembers.{self.user.pk}.{self.account.pk}")

    def test_feed_can_be_added_for_a_member(self):
        response = self.client.post("/calendar/settings/add/", {"provider": "google", "ical_url": _GOOGLE_URL, "member": self.kid.pk})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ExternalCalendarFeed.objects.get(account=self.account).member, self.kid)
        page = self.client.get("/calendar/settings/")
        self.assertContains(page, "Maya")


class CalendarViewQueryParamTestCase(_RecurringBase):
    """#436 — ?view= opens the matching FullCalendar view so a view can be
    linked to directly; the client resolves everything else (remembered
    view, phone/desktop default) when the param is absent or invalid."""

    def test_valid_view_params_map_to_fullcalendar_views(self):
        cases = {
            "month": "dayGridMonth",
            "week": "timeGridWeek",
            "day": "timeGridDay",
            "agenda": "listMonth",
        }
        for param, fc_view in cases.items():
            response = self.client.get(f"/calendar/?view={param}")
            self.assertContains(response, f'data-requested-view="{fc_view}"')

    def test_invalid_view_param_falls_back_to_empty(self):
        response = self.client.get("/calendar/?view=bogus")
        self.assertContains(response, 'data-requested-view=""')

    def test_missing_view_param_falls_back_to_empty(self):
        response = self.client.get("/calendar/")
        self.assertContains(response, 'data-requested-view=""')
