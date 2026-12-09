import pytest

from .conftest import HAS_TEST_CREDS, log_in

skip_without_creds = pytest.mark.skipif(
    not HAS_TEST_CREDS,
    reason="E2E_TEST_USERNAME/E2E_TEST_PASSWORD not configured",
)


def test_homepage_loads(bstack_page):
    response = bstack_page.goto("/")
    assert response.ok
    assert "Hey Famly" in bstack_page.title()


@skip_without_creds
def test_login_redirects_to_dashboard(bstack_page):
    log_in(bstack_page)


@skip_without_creds
def test_dashboard_loads_without_errors(bstack_page, health):
    log_in(bstack_page)
    health.reset()

    response = bstack_page.goto("/dashboard/")
    assert response.ok
    assert "Dashboard" in bstack_page.title()
    bstack_page.wait_for_load_state("networkidle")
    health.assert_clean("/dashboard/")
