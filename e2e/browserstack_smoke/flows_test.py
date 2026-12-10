"""#451 — broader production coverage on real browsers (BrowserStack).

These run against heyfamlyapp.com as the dedicated Family-tier test account
(E2E_TEST_USERNAME). Tests that create data tag it with a unique "e2e-..."
name and always remove it again — in a `finally`, so a failed assertion
part-way through doesn't leave test data behind on production.
"""

import datetime
import uuid
from urllib.parse import urlparse

from playwright.sync_api import expect

PUBLIC_PATHS = ["/", "/accounts/login/", "/onboarding/signup/", "/privacy/", "/terms/"]

MODULE_PATHS = [
    "/dashboard/",
    "/vehicles/",
    "/property/",
    "/calendar/",
    "/vacations/",
    "/cookbook/",
    "/tasks/",
    "/shopping/",
    "/school/students/",
    "/profile/",
    "/family/",
    "/help/",
    "/help/calendar/",
    "/help/whats-new/",
]


def _tag(kind):
    return f"e2e-{kind}-{uuid.uuid4().hex[:6]}"


def _submit(page):
    # Scoped to <main>: the sidebar's "Sign out" button is also type=submit.
    page.locator("main button[type=submit]").click()


def _sweep(page, health, paths):
    """Visit each path and collect every problem, so one run reports all
    broken pages instead of stopping at the first."""
    problems = []
    for path in paths:
        health.reset()
        response = page.goto(path)
        if response is None or not response.ok:
            problems.append(f"{path}: HTTP {response.status if response else 'no response'}")
            continue
        # A redirect elsewhere (e.g. /upgrade/ for a Free-tier account, or
        # back to login) still ends in a 200, so check where we landed.
        landed = urlparse(page.url).path
        if landed != path:
            problems.append(f"{path}: redirected to {landed}")
            continue
        page.wait_for_load_state("networkidle")
        problems.extend(f"{path}: {p}" for p in health.problems())
    assert not problems, "\n".join(problems)


# ── Page sweeps ───────────────────────────────────────────────────────────────

def test_public_pages_load_cleanly(bstack_page, health):
    _sweep(bstack_page, health, PUBLIC_PATHS)


def test_missing_page_returns_404(bstack_page):
    response = bstack_page.goto(f"/no-such-page-{uuid.uuid4().hex[:6]}/")
    assert response.status == 404


def test_module_pages_load_cleanly(logged_in_page, health):
    _sweep(logged_in_page, health, MODULE_PATHS)


# ── Interactions ──────────────────────────────────────────────────────────────

def _feed(page, title, start_day, days):
    end_day = start_day + datetime.timedelta(days=days)
    response = page.request.get(f"/calendar/events.json?start={start_day}T00:00:00&end={end_day}T00:00:00")
    assert response.ok, f"events.json returned {response.status}"
    return [e for e in response.json() if e["title"] == title]


def _delete_series_if_left(page, title, start_day):
    """Best-effort cleanup: delete the whole series via its delete page."""
    try:
        leftovers = _feed(page, title, start_day, 7)
    except Exception:  # noqa: BLE001 — cleanup must never mask the real failure
        return
    for pk in {e["extendedProps"]["pk"] for e in leftovers}:
        page.goto(f"/calendar/event/{pk}/delete/")
        page.get_by_role("button", name="Delete Event").click()
        page.wait_for_url("**/calendar/")


def test_repeating_event_create_and_delete_all(logged_in_page):
    """#424 on real browsers: datetime-local/number inputs, the repeat
    select and radios, then deleting the whole series from one occurrence."""
    page = logged_in_page
    title = _tag("event")
    today = datetime.date.today()

    try:
        page.goto("/calendar/event/add/")
        page.fill("#id_title", title)
        page.fill("#id_start", f"{today.isoformat()}T12:00")
        page.fill("#id_end", f"{today.isoformat()}T13:00")
        page.select_option("#id_recurrence", "daily")
        page.check("input[name=ends][value=after]")
        page.fill("#id_recurrence_count", "3")
        _submit(page)
        page.wait_for_url("**/calendar/")

        assert len(_feed(page, title, today, 5)) == 3

        page.locator(".fc-event-title", has_text=title).first.click()
        expect(page.get_by_text("Daily, 3 times")).to_be_visible()
        page.get_by_role("link", name="Delete").click()
        page.check("input[name=scope][value=all]")
        page.get_by_role("button", name="Delete Event").click()
        page.wait_for_url("**/calendar/")

        assert _feed(page, title, today, 5) == []
    finally:
        _delete_series_if_left(page, title, today)


def test_dashboard_shopping_quick_add(logged_in_page):
    """HTMX quick-add on the dashboard, then removal via "Got it"."""
    page = logged_in_page
    name = _tag("item")

    try:
        page.goto("/dashboard/")
        box = page.locator("#shopping-items input[name=name]")
        box.fill(name)
        box.press("Enter")
        row = page.locator("#shopping-items li", has_text=name)
        expect(row).to_be_visible()
        # Swapped in place by HTMX — the page itself must not have navigated.
        assert page.url.endswith("/dashboard/")

        row.get_by_role("link", name="Got it").click()
        page.get_by_role("button", name="Remove").click()
        page.goto("/shopping/")
        expect(page.get_by_text(name)).to_have_count(0)
    finally:
        page.goto("/shopping/")
        leftover = page.locator("li, tr", has_text=name)
        if leftover.count():
            leftover.first.get_by_role("link", name="Del", exact=True).click()
            page.get_by_role("button", name="Remove").click()


def test_task_status_change_on_board(logged_in_page):
    """HTMX status change on the task board."""
    page = logged_in_page
    title = _tag("task")

    def card():
        return page.locator("div.shadow-sm.p-4.mb-3", has_text=title)

    try:
        page.goto("/tasks/new/")
        page.fill("#id_title", title)
        _submit(page)
        page.wait_for_url("**/tasks/")
        expect(card()).to_be_visible()

        card().get_by_role("button", name="→ Start").click()
        expect(card().get_by_role("button", name="✓ Done")).to_be_visible()

        card().get_by_role("link", name="Del", exact=True).click()
        page.get_by_role("button", name="Yes, delete").click()
        page.wait_for_url("**/tasks/")
        expect(card()).to_have_count(0)
    finally:
        page.goto("/tasks/")
        if card().count():
            card().get_by_role("link", name="Del", exact=True).click()
            page.get_by_role("button", name="Yes, delete").click()


def test_event_form_repeat_controls_toggle(logged_in_page):
    """The repeat section's show/hide JS works in each browser."""
    page = logged_in_page
    page.goto("/calendar/event/add/")
    expect(page.locator("#weekdays-container")).to_be_hidden()
    page.select_option("#id_recurrence", "weekly")
    expect(page.locator("#weekdays-container")).to_be_visible()
    expect(page.locator("#until-container")).to_be_hidden()
    page.check("input[name=ends][value=on]")
    expect(page.locator("#until-container")).to_be_visible()


def test_family_member_color_picker(logged_in_page):
    """#426 — the Family page's <input type=color>, which Safari renders
    and fills differently from Chrome. Adds a member, then removes them."""
    page = logged_in_page
    name = _tag("member")

    def row():
        return page.locator("main li", has_text=name)

    try:
        page.goto("/family/add/")
        page.fill("#id_name", name)
        page.fill("#id_color", "#10b981")
        page.check("#id_is_kid")
        _submit(page)
        page.wait_for_url("**/family/")
        expect(row()).to_be_visible()
        expect(row().get_by_text("Kid", exact=True)).to_be_visible()
        swatch = row().locator("span[aria-hidden=true]")
        expect(swatch).to_have_css("background-color", "rgb(16, 185, 129)")

        row().get_by_role("link", name="Remove").click()
        page.get_by_role("button", name="Remove").click()
        page.wait_for_url("**/family/")
        expect(row()).to_have_count(0)
    finally:
        page.goto("/family/")
        if row().count():
            row().get_by_role("link", name="Remove").click()
            page.get_by_role("button", name="Remove").click()


def test_phone_width_menu_and_calendar(logged_in_page):
    """#456 — at phone width the sidebar hides behind the ☰ button, pages
    don't scroll sideways, and the calendar opens on its List view.
    Read-only; nothing is created on production. Real Safari vs. Chrome is
    the point here, so this one stays on BrowserStack (the rest of the
    phone checks are in the local suite, e2e/coverage_test.py)."""
    page = logged_in_page
    page.set_viewport_size({"width": 390, "height": 844})

    def fits():
        width = page.evaluate("document.documentElement.scrollWidth")
        assert width <= 390, f"{page.url} is {width}px wide on a 390px screen"

    page.goto("/dashboard/")
    sidebar = page.locator("[data-testid=sidebar]")
    expect(sidebar).not_to_be_in_viewport()
    fits()
    page.locator("[data-testid=menu-button]").click()
    expect(sidebar).to_be_in_viewport()
    sidebar.get_by_role("link", name="Calendar").click()
    page.wait_for_url("**/calendar/")
    expect(sidebar).not_to_be_in_viewport()
    expect(page.locator(".fc-list, .fc-list-empty").first).to_be_visible()
    expect(page.locator(".fc-footer-toolbar").get_by_role("button", name="Month")).to_be_visible()
    fits()

    for path in ["/tasks/", "/shopping/", "/profile/"]:
        page.goto(path)
        fits()
