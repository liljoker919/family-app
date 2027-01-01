"""Fast deploy/nightly smoke suite (#485) — catches a bad deploy within
minutes instead of the next nightly run or weekly BrowserStack check.

Read-mostly by design: it only signs in and reads. Against production it
never creates, edits or deletes anything.

Runs against one of two targets, picked by the SMOKE_TARGET env var:
- "local" (default): a throwaway live_server + a freshly seeded Family-tier
  account, same as the rest of e2e/. Used by the nightly e2e.yml run.
- "production": the real https://heyfamlyapp.com (or BASE_URL) + the
  dedicated E2E_TEST_USERNAME/E2E_TEST_PASSWORD account already used by
  browserstack-weekly.yml. Used by deploy.yml after every deploy, and by
  workflow_dispatch with target=production.

Kept in its own module (not e2e/browserstack_smoke/) because it runs with a
plain local Playwright browser, not a BrowserStack CDP tunnel, and needs to
work with no database at all when pointed at production.
"""

import os

import pytest
from playwright.sync_api import expect

from e2e.helpers import DEFAULT_PASSWORD, PageHealth

SMOKE_TARGET = os.environ.get("SMOKE_TARGET", "local")
BASE_URL = os.environ.get("BASE_URL", "https://heyfamlyapp.com")
E2E_TEST_USERNAME = os.environ.get("E2E_TEST_USERNAME")
E2E_TEST_PASSWORD = os.environ.get("E2E_TEST_PASSWORD")

pytestmark = pytest.mark.smoke


def _sign_in(page, base_url, username, password):
    page.goto(f"{base_url}/accounts/login/")
    page.get_by_label("Username").fill(username)
    page.get_by_label("Password").fill(password)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_url("**/dashboard/")


@pytest.fixture
def smoke_page(request, browser):
    """(page, base_url, username, password) for the selected SMOKE_TARGET.

    Deliberately avoids requesting `live_server`/`db` (via fixture
    parameters) unless actually targeting "local" — a production-targeted
    run has no test database to set up.
    """
    if SMOKE_TARGET == "production":
        if not (E2E_TEST_USERNAME and E2E_TEST_PASSWORD):
            pytest.skip("E2E_TEST_USERNAME/E2E_TEST_PASSWORD not configured")
        base_url, username, password = BASE_URL, E2E_TEST_USERNAME, E2E_TEST_PASSWORD
    else:
        live_server = request.getfixturevalue("live_server")
        account_factory = request.getfixturevalue("account_factory")
        user, _account = account_factory(tier="family", username="smoke_user")
        base_url, username, password = live_server.url, user.username, DEFAULT_PASSWORD

    context = browser.new_context()
    page = context.new_page()
    try:
        yield page, base_url, username, password
    finally:
        context.close()


def test_landing_page_loads(smoke_page):
    page, base_url, _username, _password = smoke_page
    health = PageHealth(page)

    response = page.goto(base_url)
    assert response.ok
    assert page.title() == "Hey Famly — One Place for Everything Your Family Runs On"
    expect(page.get_by_text("Start Free").first).to_be_visible()

    page.wait_for_load_state("networkidle")
    health.assert_clean("landing page")


def test_sign_in_reaches_dashboard(smoke_page):
    page, base_url, username, password = smoke_page
    _sign_in(page, base_url, username, password)
    assert page.url.rstrip("/").endswith("/dashboard")


def test_dashboard_renders_without_errors(smoke_page):
    page, base_url, username, password = smoke_page
    health = PageHealth(page)

    _sign_in(page, base_url, username, password)
    page.wait_for_load_state("networkidle")

    assert "Dashboard" in page.title()
    expect(page.get_by_role("heading", name="Today & Tomorrow")).to_be_visible()
    health.assert_clean("/dashboard/")


def test_calendar_month_view_loads(smoke_page):
    page, base_url, username, password = smoke_page
    health = PageHealth(page)

    _sign_in(page, base_url, username, password)
    response = page.goto(f"{base_url}/calendar/")
    assert response.ok
    expect(page.locator(".fc-dayGridMonth-view")).to_be_visible()

    page.wait_for_load_state("networkidle")
    health.assert_clean("/calendar/ (Month view)")


def test_calendar_agenda_view_loads(smoke_page):
    page, base_url, username, password = smoke_page
    health = PageHealth(page)

    _sign_in(page, base_url, username, password)
    page.goto(f"{base_url}/calendar/")
    page.get_by_role("button", name="Agenda", exact=True).click()
    expect(page.locator(".fc-listMonth-view")).to_be_visible()

    page.wait_for_load_state("networkidle")
    health.assert_clean("/calendar/ (Agenda view)")


def test_tasks_shopping_cookbook_load(smoke_page):
    page, base_url, username, password = smoke_page
    health = PageHealth(page)

    _sign_in(page, base_url, username, password)

    problems = []
    for path in ["/tasks/", "/shopping/", "/cookbook/"]:
        health.reset()
        response = page.goto(f"{base_url}{path}")
        if response is None or not response.ok:
            problems.append(f"{path}: HTTP {response.status if response else 'no response'}")
            continue
        page.wait_for_load_state("networkidle")
        problems.extend(f"{path}: {p}" for p in health.problems())
    assert not problems, "\n".join(problems)


def test_sign_out(smoke_page):
    page, base_url, username, password = smoke_page
    _sign_in(page, base_url, username, password)

    page.get_by_role("button", name="Sign out").click()
    page.wait_for_url("**/accounts/login/")
    expect(page.get_by_label("Username")).to_be_visible()
