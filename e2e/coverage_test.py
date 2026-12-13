"""#456 — browser coverage for phone-sized screens and the modules that had
no browser test yet: School, kid logins, Calendar Sync, "this and following"
on repeating events, the Family page, Profile, and invites.

Runs in the local nightly suite (live_server + Chromium), so it can create
and delete anything freely. Only the phone-layout check is repeated on
BrowserStack (browserstack_smoke/flows_test.py), where Safari vs. Chrome
actually differ.
"""

import datetime
import io

import pytest
from playwright.sync_api import expect

from e2e.helpers import DEFAULT_PASSWORD, create_account, login_as

pytestmark = pytest.mark.django_db

PHONE = {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True}


def _submit(page):
    page.locator("main button[type=submit]").click()


def _phone_page(browser, live_server, username, tier="family"):
    user, account = create_account(tier=tier, username=username)
    context = browser.new_context(**PHONE)
    login_as(context, live_server, user)
    return context, context.new_page(), user, account


def _fits_the_screen(page):
    """No sideways scrolling: nothing is wider than the phone."""
    width = page.evaluate("document.documentElement.scrollWidth")
    assert width <= PHONE["viewport"]["width"], f"{page.url} is {width}px wide on a 390px screen"


# ── Phone-sized screens ────────────────────────────────────────────────────


def test_phone_menu_opens_navigates_and_closes(live_server, browser):
    context, page, _user, _account = _phone_page(browser, live_server, "phone_nav")
    try:
        page.goto(f"{live_server.url}/dashboard/")
        sidebar = page.locator("[data-testid=sidebar]")
        expect(sidebar).not_to_be_in_viewport()
        _fits_the_screen(page)

        page.locator("[data-testid=menu-button]").click()
        expect(sidebar).to_be_in_viewport()
        expect(page.locator("[data-testid=menu-button]")).to_have_attribute("aria-expanded", "true")

        # Tapping the dimmed backdrop closes it again.
        page.locator("[data-testid=sidebar-backdrop]").click(position={"x": 370, "y": 400})
        expect(sidebar).not_to_be_in_viewport()

        page.locator("[data-testid=menu-button]").click()
        sidebar.get_by_role("link", name="Tasks").click()
        page.wait_for_url(f"{live_server.url}/tasks/")
        expect(sidebar).not_to_be_in_viewport()

        for path in ["/tasks/", "/shopping/", "/vehicles/", "/school/students/", "/family/", "/profile/", "/help/"]:
            page.goto(f"{live_server.url}{path}")
            _fits_the_screen(page)
    finally:
        context.close()


def test_phone_calendar_list_view_switcher_and_popup(live_server, browser):
    from calendar_events.models import CalendarEvent  # noqa: PLC0415
    from django.utils import timezone  # noqa: PLC0415

    context, page, _user, account = _phone_page(browser, live_server, "phone_cal")
    try:
        start = timezone.localtime().replace(hour=15, minute=0, second=0, microsecond=0)
        CalendarEvent.objects.create(account=account, title="Soccer practice", start=start,
                                     end=start + datetime.timedelta(hours=1))

        page.goto(f"{live_server.url}/calendar/")
        # Phones open on the List view, with the switcher under the calendar.
        expect(page.locator(".fc-list")).to_be_visible()
        switcher = page.locator(".fc-footer-toolbar")
        expect(switcher.get_by_role("button", name="Month")).to_be_visible()
        _fits_the_screen(page)

        page.locator(".fc-list-event-title", has_text="Soccer practice").click()
        modal = page.locator("#event-modal")
        expect(modal).to_be_visible()
        expect(modal).to_contain_text("Soccer practice")
        expect(modal.get_by_role("link", name="Edit")).to_be_in_viewport()
        page.keyboard.press("Escape")
        expect(modal).to_be_hidden()

        switcher.get_by_role("button", name="Week").click()
        expect(page.locator(".fc-timeGridWeek-view")).to_be_visible()
        switcher.get_by_role("button", name="Month").click()
        expect(page.locator(".fc-dayGridMonth-view")).to_be_visible()
        _fits_the_screen(page)
    finally:
        context.close()


def test_phone_dashboard_cards_and_quick_add(live_server, browser):
    from shopping.models import ShoppingItem  # noqa: PLC0415

    context, page, _user, account = _phone_page(browser, live_server, "phone_dash")
    try:
        page.goto(f"{live_server.url}/dashboard/")
        _fits_the_screen(page)
        box = page.get_by_placeholder("Add an item and press Enter")
        box.scroll_into_view_if_needed()
        box.fill("Bananas")
        box.press("Enter")
        expect(page.get_by_text("Bananas")).to_be_visible()
        assert ShoppingItem.objects.filter(account=account, name="Bananas").exists()
        _fits_the_screen(page)
    finally:
        context.close()


# ── School and kid logins ──────────────────────────────────────────────────


def test_school_student_course_and_assignment(live_server, make_authenticated_page):
    from school.models import Course  # noqa: PLC0415

    page, _user, _account = make_authenticated_page(tier="family", username="school_parent")

    page.goto(f"{live_server.url}/school/students/")
    page.get_by_role("link", name="Add Student").first.click()
    page.fill("#id_name", "Maya")
    page.fill("#id_school_name", "Oak Elementary")
    page.fill("#id_grade_level", "4th")
    _submit(page)
    page.wait_for_url(f"{live_server.url}/school/students/")
    page.get_by_role("link", name="View Details").first.click()
    page.wait_for_url("**/school/students/*/")
    expect(page.get_by_text("Oak Elementary")).to_be_visible()

    page.get_by_role("link", name="Add Course").first.click()
    page.fill("#id_name", "Science")
    page.locator("#id_color").fill("#16a34a")  # the color picker
    page.fill("#id_instructor", "Ms. Rivera")
    _submit(page)
    page.wait_for_url("**/school/students/*/")
    expect(page.get_by_text("Science")).to_be_visible()
    assert Course.objects.get(name="Science").color.lower() == "#16a34a"

    page.locator("tr", has_text="Science").get_by_role("link", name="View").click()
    page.wait_for_url("**/school/courses/*/")
    page.get_by_role("link", name="Add Assignment").first.click()
    page.fill("#id_title", "Volcano project")
    page.select_option("#id_type", "project")
    page.fill("#id_due_date", (datetime.date.today() + datetime.timedelta(days=3)).isoformat())
    _submit(page)
    page.wait_for_url("**/school/courses/*/")
    expect(page.get_by_text("Volcano project")).to_be_visible()

    page.goto(f"{live_server.url}/dashboard/")
    expect(page.get_by_text("Volcano project")).to_be_visible()  # Due Soon card


def test_kid_login_lands_on_agenda_and_ticks_off_work(live_server, browser, make_authenticated_page):
    from django.utils.timezone import localdate  # noqa: PLC0415
    from school.models import Assignment, Course, Student  # noqa: PLC0415

    page, _user, account = make_authenticated_page(tier="family", username="kid_parent")
    student = Student.objects.create(account=account, name="Leo")
    course = Course.objects.create(account=account, student=student, name="Math", color="#2563eb")
    Assignment.objects.create(account=account, course=course, student=student, title="Fractions worksheet",
                              due_date=localdate())  # the agenda lists Mon-Sun; tomorrow is next week on a Sunday

    # Parent gives Leo a login from his student page.
    page.goto(f"{live_server.url}/school/students/{student.pk}/")
    page.fill("input[name=username]", "leo_kid")
    page.fill("input[name=password1]", DEFAULT_PASSWORD)
    page.fill("input[name=password2]", DEFAULT_PASSWORD)
    expect(page.locator("[data-testid=kid-consent-notice]")).to_contain_text("never")
    page.check("[data-testid=kid-consent-checkbox]")
    page.get_by_role("button", name="Give Access").click()
    expect(page.get_by_text("can log in as")).to_be_visible()

    # Leo signs in through the real login page on his own device.
    kid_context = browser.new_context()
    try:
        kid = kid_context.new_page()
        kid.goto(f"{live_server.url}/accounts/login/")
        kid.fill("#id_username", "leo_kid")
        kid.fill("#id_password", DEFAULT_PASSWORD)
        kid.locator("main button[type=submit], form button[type=submit]").first.click()
        kid.wait_for_url(f"{live_server.url}/school/agenda/")

        nav = kid.locator("[data-testid=sidebar] nav")
        expect(nav.get_by_role("link", name="My Agenda")).to_be_visible()
        expect(nav.get_by_role("link", name="Vehicles")).to_have_count(0)
        expect(nav.get_by_role("link", name="Tasks")).to_have_count(0)
        expect(nav.get_by_role("link", name="Lists")).to_be_visible()  # #448

        for parent_page in ["/vehicles/", "/tasks/", "/family/", "/profile/"]:
            kid.goto(f"{live_server.url}{parent_page}")
            kid.wait_for_url(f"{live_server.url}/school/agenda/")

        row = kid.locator("#agenda-assignments")
        row.get_by_role("button", name="→ Start").click()
        row.get_by_role("button", name="✓ Done").click()
        expect(row.get_by_role("button", name="↩ Reopen")).to_be_visible()
        assert Assignment.objects.get(title="Fractions worksheet").status == "done"
    finally:
        kid_context.close()


# ── Calendar ───────────────────────────────────────────────────────────────


def test_calendar_sync_add_webcal_feed_and_remove(live_server, make_authenticated_page):
    from calendar_events.models import ExternalCalendarFeed  # noqa: PLC0415

    page, _user, account = make_authenticated_page(tier="family", username="feed_user")
    page.goto(f"{live_server.url}/calendar/settings/")
    page.select_option("select[name=provider]", "icloud")
    page.fill("input[name=ical_url]", "webcal://p42-caldav.icloud.com/published/2/e2e-test-feed")
    page.get_by_role("button", name="Add").click()
    page.wait_for_url(f"{live_server.url}/calendar/settings/")

    feed = ExternalCalendarFeed.objects.get(account=account)
    assert feed.ical_url == "https://p42-caldav.icloud.com/published/2/e2e-test-feed"  # webcal:// converted
    expect(page.get_by_text("iCloud (Apple Calendar)").last).to_be_visible()

    page.get_by_role("button", name="Remove").click()
    page.wait_for_url(f"{live_server.url}/calendar/settings/")
    assert not ExternalCalendarFeed.objects.filter(account=account).exists()


def test_calendar_repeating_event_edit_and_delete_this_and_following(live_server, make_authenticated_page):
    """#424 — "This and following" splits the series in the browser."""
    page, _user, _account = make_authenticated_page(tier="family", username="series_user")

    today = datetime.date.today()
    window = (
        f"{live_server.url}/calendar/events.json"
        f"?start={today.isoformat()}T00:00:00&end={(today + datetime.timedelta(days=7)).isoformat()}T00:00:00"
    )

    def titles():
        return sorted(e["title"] for e in page.request.get(window).json() if "Walk" in e["title"])

    page.goto(f"{live_server.url}/calendar/event/add/")
    page.fill("#id_title", "Dog Walk")
    page.fill("#id_start", f"{today.isoformat()}T12:00")
    page.fill("#id_end", f"{today.isoformat()}T12:30")
    page.select_option("#id_recurrence", "daily")
    page.check("input[name=ends][value=after]")
    page.fill("#id_recurrence_count", "4")
    _submit(page)
    page.wait_for_url(f"{live_server.url}/calendar/")
    assert titles() == ["Dog Walk"] * 4

    # Edit from the 3rd day on: days 1-2 keep the old title.
    third = (today + datetime.timedelta(days=2)).isoformat()
    page.locator(f"td[data-date='{third}'] .fc-event-title", has_text="Dog Walk").click()
    page.locator("#event-modal").get_by_role("link", name="Edit").click()
    page.check("input[name=scope][value=following]")
    page.fill("#id_title", "Long Walk")
    _submit(page)
    page.wait_for_url(f"{live_server.url}/calendar/")
    assert titles() == ["Dog Walk", "Dog Walk", "Long Walk", "Long Walk"]

    # Delete from the 2nd day on. The edit above made days 3-4 their own
    # series, so they stay; only Dog Walk's day 2 goes.
    second = (today + datetime.timedelta(days=1)).isoformat()
    page.locator(f"td[data-date='{second}'] .fc-event-title", has_text="Dog Walk").click()
    page.locator("#event-modal").get_by_role("link", name="Delete").click()
    page.check("input[name=scope][value=following]")
    page.get_by_role("button", name="Delete Event").click()
    page.wait_for_url(f"{live_server.url}/calendar/")
    assert titles() == ["Dog Walk", "Long Walk", "Long Walk"]


# ── Family, Profile, invites ───────────────────────────────────────────────


def test_family_page_reorder_and_edit_member(live_server, make_authenticated_page):
    from core.models import FamilyMember  # noqa: PLC0415

    page, _user, account = make_authenticated_page(tier="family", username="fam_owner")
    FamilyMember.objects.create(account=account, name="Maya", is_kid=True)
    FamilyMember.objects.create(account=account, name="Leo", is_kid=True)

    def order():
        return [n.strip() for n in page.locator("main ul li p.font-semibold").all_inner_texts()]

    page.goto(f"{live_server.url}/family/")
    assert order()[-2:] == ["Maya", "Leo"]

    page.get_by_role("button", name="Move Leo up").click()
    page.wait_for_url(f"{live_server.url}/family/")
    assert order()[-2:] == ["Leo", "Maya"]

    page.locator("li", has_text="Maya").get_by_role("link", name="Edit").click()
    page.fill("#id_name", "Maya Rose")
    page.locator("#id_color").fill("#db2777")
    _submit(page)
    page.wait_for_url(f"{live_server.url}/family/")
    expect(page.get_by_text("Maya Rose", exact=True)).to_be_visible()
    assert FamilyMember.objects.get(account=account, name="Maya Rose").color.lower() == "#db2777"


def test_profile_avatar_password_and_data_export(live_server, browser, make_authenticated_page):
    from PIL import Image  # noqa: PLC0415

    page, user, _account = make_authenticated_page(tier="family", username="profile_user")
    page.goto(f"{live_server.url}/profile/")

    png = io.BytesIO()
    Image.new("RGB", (64, 64), "#DA6C4A").save(png, format="PNG")
    page.locator("input[name=avatar]").set_input_files(
        files=[{"name": "me.png", "mimeType": "image/png", "buffer": png.getvalue()}],
    )
    page.get_by_role("button", name="Upload").click()
    page.wait_for_url(f"{live_server.url}/profile/")
    expect(page.locator("main img[src*='/media/']").first).to_be_visible()

    with page.expect_download() as download_info:
        page.get_by_role("link", name="Export my data").click()
    assert download_info.value.suggested_filename.endswith(".zip")

    page.goto(f"{live_server.url}/accounts/password_change/")
    page.fill("#id_old_password", DEFAULT_PASSWORD)
    page.fill("#id_new_password1", "An0ther-Secret-Phrase!")
    page.fill("#id_new_password2", "An0ther-Secret-Phrase!")
    _submit(page)
    page.wait_for_url("**/password_change/done/")

    # The new password works on a fresh sign-in.
    fresh = browser.new_context()
    try:
        p2 = fresh.new_page()
        p2.goto(f"{live_server.url}/accounts/login/")
        p2.fill("#id_username", user.username)
        p2.fill("#id_password", "An0ther-Secret-Phrase!")
        p2.locator("form button[type=submit]").first.click()
        p2.wait_for_url(f"{live_server.url}/dashboard/")
    finally:
        fresh.close()


def test_invite_send_and_accept(live_server, browser, make_authenticated_page):
    from core.models import FamilyMembership  # noqa: PLC0415
    from invitations.utils import get_invitation_model  # noqa: PLC0415

    page, _user, account = make_authenticated_page(tier="family", username="inviter")
    page.goto(f"{live_server.url}/invite/")
    page.fill("input[name=email]", "spouse@example.com")
    page.locator("main form[action$='/invite/send/'] button[type=submit]").click()
    page.wait_for_url(f"{live_server.url}/invite/")
    expect(page.get_by_text("spouse@example.com", exact=True)).to_be_visible()

    # The emailed link, opened in the invitee's own browser.
    key = get_invitation_model().objects.get(email="spouse@example.com").key
    invitee = browser.new_context()
    try:
        p2 = invitee.new_page()
        p2.goto(f"{live_server.url}/invitations/accept-invite/{key}/")
        p2.wait_for_url(f"{live_server.url}/onboarding/signup/")
        expect(p2.get_by_text("spouse@example.com")).to_be_visible()
        p2.fill("input[name=username]", "spouse")
        p2.fill("input[name=password1]", DEFAULT_PASSWORD)
        p2.fill("input[name=password2]", DEFAULT_PASSWORD)
        p2.locator("form button[type=submit]").first.click()
        p2.wait_for_url(f"{live_server.url}/dashboard/")
        assert FamilyMembership.objects.filter(account=account, user__username="spouse", role="member").exists()
    finally:
        invitee.close()
