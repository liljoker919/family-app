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

Only one test (test_sign_in_reaches_dashboard) actually submits the login
form — every other test reuses the browser storage state it produces via a
module-scoped fixture. django-ratelimit caps /accounts/login/ at 5/m, well
below the one-per-test login this suite used to do.
"""

import os

import pytest
from playwright.sync_api import expect

from e2e.helpers import DEFAULT_PASSWORD, PageHealth, create_account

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


@pytest.fixture(scope="module")
def _target(request):
    """(base_url, username, password) for the selected SMOKE_TARGET, resolved
    once per module.

    For "local", the account is created directly via the ORM (not the
    `account_factory`/`db` fixtures, which are function-scoped and can't be
    used from a module-scoped fixture) using `django_db_blocker`, exactly
    the mechanism pytest-django's own docs recommend for db access from
    non-function-scoped fixtures.
    """
    if SMOKE_TARGET == "production":
        if not (E2E_TEST_USERNAME and E2E_TEST_PASSWORD):
            pytest.skip("E2E_TEST_USERNAME/E2E_TEST_PASSWORD not configured")
        return BASE_URL, E2E_TEST_USERNAME, E2E_TEST_PASSWORD

    request.getfixturevalue("django_db_setup")
    live_server = request.getfixturevalue("live_server")
    django_db_blocker = request.getfixturevalue("django_db_blocker")
    with django_db_blocker.unblock():
        user, _account = create_account(tier="family", username="smoke_user")
    return live_server.url, user.username, DEFAULT_PASSWORD


@pytest.fixture(scope="module")
def _storage_state(_target, browser):
    """Signs in once for the whole module and hands back the resulting
    browser storage state, so every other smoke test can start already
    authenticated without its own trip through the login form."""
    base_url, username, password = _target
    context = browser.new_context()
    page = context.new_page()
    _sign_in(page, base_url, username, password)
    state = context.storage_state()
    context.close()
    return state


@pytest.fixture
def smoke_page(_target, browser):
    """An unauthenticated (page, base_url, username, password) — only for
    tests that need the real sign-in form themselves (the landing page,
    and the one test exercising sign-in)."""
    base_url, username, password = _target

    context = browser.new_context()
    page = context.new_page()
    try:
        yield page, base_url, username, password
    finally:
        context.close()


@pytest.fixture
def authenticated_page(_target, _storage_state, browser):
    """An already-signed-in (page, base_url), reusing the module's single
    sign-in via its captured storage state."""
    base_url, _username, _password = _target

    context = browser.new_context(storage_state=_storage_state)
    page = context.new_page()
    try:
        yield page, base_url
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


def test_dashboard_renders_without_errors(authenticated_page):
    page, base_url = authenticated_page
    health = PageHealth(page)

    response = page.goto(f"{base_url}/dashboard/")
    assert response.ok
    page.wait_for_load_state("networkidle")

    assert "Dashboard" in page.title()
    expect(page.get_by_role("heading", name="Today & Tomorrow")).to_be_visible()
    health.assert_clean("/dashboard/")


def test_calendar_month_view_loads(authenticated_page):
    page, base_url = authenticated_page
    health = PageHealth(page)

    response = page.goto(f"{base_url}/calendar/")
    assert response.ok
    expect(page.locator(".fc-dayGridMonth-view")).to_be_visible()

    page.wait_for_load_state("networkidle")
    health.assert_clean("/calendar/ (Month view)")


def test_calendar_agenda_view_loads(authenticated_page):
    page, base_url = authenticated_page
    health = PageHealth(page)

    page.goto(f"{base_url}/calendar/")
    page.get_by_role("button", name="Agenda", exact=True).click()
    expect(page.locator(".fc-listMonth-view")).to_be_visible()

    page.wait_for_load_state("networkidle")
    health.assert_clean("/calendar/ (Agenda view)")


def test_tasks_shopping_cookbook_load(authenticated_page):
    page, base_url = authenticated_page
    health = PageHealth(page)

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


def test_sign_out(authenticated_page):
    page, base_url = authenticated_page
    page.goto(f"{base_url}/dashboard/")

    page.get_by_role("button", name="Sign out").click()
    page.wait_for_url("**/accounts/login/")
    expect(page.get_by_label("Username")).to_be_visible()
