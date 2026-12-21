"""#436 — calendar Day and Agenda views in a real browser: switching to Day,
the picked view surviving a reload, and the mobile Agenda default."""

import datetime

import pytest
from django.utils import timezone
from playwright.sync_api import expect

from e2e.helpers import login_as

pytestmark = pytest.mark.django_db


def _event_today(account, title="Dentist"):
    """An all-day event at noon today — noon avoids the event landing on the
    wrong side of midnight when converted between the server's timezone
    (America/New_York) and the event's own (also America/New_York by
    default)."""
    from calendar_events.models import CalendarEvent  # noqa: PLC0415

    today = timezone.localdate()
    start = timezone.make_aware(datetime.datetime.combine(today, datetime.time(12, 0)))
    return CalendarEvent.objects.create(account=account, title=title, start=start, all_day=True, recurrence="")


def test_switch_to_day_view_shows_todays_event_and_persists_on_reload(live_server, make_authenticated_page):
    page, _user, account = make_authenticated_page(tier="family", username="cal_day_user")
    _event_today(account)

    page.goto(f"{live_server.url}/calendar/")
    page.get_by_role("button", name="Day", exact=True).click()
    expect(page.locator(".fc-timeGridDay-view")).to_be_visible()
    expect(page.locator("#calendar")).to_contain_text("Dentist")

    page.reload()
    expect(page.locator(".fc-timeGridDay-view")).to_be_visible()


def test_view_query_param_opens_that_view_directly(live_server, make_authenticated_page):
    page, _user, _account = make_authenticated_page(tier="family", username="cal_link_user")

    page.goto(f"{live_server.url}/calendar/?view=day")
    expect(page.locator(".fc-timeGridDay-view")).to_be_visible()


def test_phone_viewport_opens_in_agenda(live_server, browser, account_factory):
    user, _account = account_factory(tier="family", username="cal_phone_user")
    context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        login_as(context, live_server, user)
        page = context.new_page()
        page.goto(f"{live_server.url}/calendar/")
        expect(page.locator(".fc-listMonth-view")).to_be_visible()
        expect(page.get_by_role("button", name="Agenda", exact=True)).to_be_visible()
    finally:
        context.close()
