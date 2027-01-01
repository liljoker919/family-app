"""#506 — PWA install support: the manifest is valid and parses as the
right shape, and the service worker actually registers in a real browser on
the dashboard (not just present in the page markup)."""

import pytest

pytestmark = pytest.mark.django_db


def test_manifest_valid_and_service_worker_registers(live_server, make_authenticated_page):
    page, _user, _account = make_authenticated_page(tier="family")

    page.goto(f"{live_server.url}/dashboard/")

    manifest_href = page.locator('link[rel="manifest"]').get_attribute("href")
    assert manifest_href

    manifest = page.evaluate("url => fetch(url).then(r => r.json())", manifest_href)
    assert manifest["name"] == "Hey Famly"
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"
    sizes_and_purposes = {(icon["sizes"], icon["purpose"]) for icon in manifest["icons"]}
    assert ("192x192", "any") in sizes_and_purposes
    assert ("512x512", "any") in sizes_and_purposes
    assert ("512x512", "maskable") in sizes_and_purposes

    page.wait_for_function("navigator.serviceWorker.getRegistrations().then(rs => rs.length > 0)")
    scope = page.evaluate("navigator.serviceWorker.getRegistrations().then(rs => rs[0].scope)")
    assert scope == f"{live_server.url}/"
