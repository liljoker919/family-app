"""#432 — wall display in a real browser: a parent adds a display, a tablet
pairs with the code, ticks off a chore and a list item, and is signed out
once the parent removes it."""

import re

import pytest
from django.utils import timezone
from playwright.sync_api import expect

pytestmark = pytest.mark.django_db

SHOTS = None  # set to a folder path to save screenshots while developing


def test_parent_pairs_tablet_which_ticks_things_off_until_removed(live_server, browser, make_authenticated_page):
    from chores.models import Chore, ChoreCompletion  # noqa: PLC0415
    from core.models import FamilyMember  # noqa: PLC0415
    from shopping.models import ShoppingItem  # noqa: PLC0415

    parent_page, _user, account = make_authenticated_page(tier="family", username="display_parent")
    sam = FamilyMember.objects.create(account=account, name="Sam", is_kid=True, emoji="🦖", color="#16a34a")
    chore = Chore.objects.create(account=account, title="Feed dog", emoji="🐶", start_date=timezone.localdate())
    chore.assignees.set([sam])
    milk = ShoppingItem.objects.create(account=account, name="Milk")

    # Parent: Profile -> Manage displays -> add one, read its code.
    parent_page.goto(f"{live_server.url}/profile/")
    parent_page.get_by_role("link", name="Manage displays").click()
    parent_page.fill("#display-name", "Kitchen")
    parent_page.get_by_role("button", name="+ Add display").click()
    code = parent_page.locator("[data-testid=pairing-code]").inner_text().strip()
    assert len(code) == 6

    # Tablet: a fresh browser with no login enters the code.
    tablet = browser.new_context(viewport={"width": 1280, "height": 800}, has_touch=True)
    try:
        page = tablet.new_page()
        page.goto(f"{live_server.url}/display/")
        expect(page).to_have_url(f"{live_server.url}/display/pair/")
        page.fill("#code", code.lower())
        page.get_by_role("button", name="Connect").click()
        expect(page.locator("[data-testid=panel-today]")).to_be_visible()
        expect(page.locator("[data-testid=display-home]")).to_contain_text(account.name)

        # Tick Sam's chore on the Today panel.
        column = page.locator("[data-testid=display-chore-column][data-member=Sam]")
        expect(column).to_contain_text("0 of 1 done")
        column.locator("[data-testid=display-chore-tick]").click()
        expect(column).to_contain_text("All done!")
        assert ChoreCompletion.objects.filter(chore=chore, member=sam).exists()
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/display_today_landscape.png")

        # Lists tab: tick Milk.
        page.locator("[data-tab=lists]").click()
        item = page.locator("[data-testid=display-item-tick]", has_text="Milk")
        item.click()
        expect(page.locator("[data-testid=display-item-tick]", has_text="Milk")).to_have_attribute("data-done", "true")
        milk.refresh_from_db()
        assert milk.checked

        for tab in ("week", "chores", "meals"):
            page.locator(f"[data-tab={tab}]").click()
            expect(page.locator(f"[data-testid=panel-{tab}]")).to_be_visible()
            if SHOTS:
                page.screenshot(path=f"{SHOTS}/display_{tab}_landscape.png")

        # The tablet can't open parent pages.
        page.goto(f"{live_server.url}/profile/")
        expect(page).to_have_url(f"{live_server.url}/accounts/login/?next=/profile/")

        page.set_viewport_size({"width": 800, "height": 1280})
        page.goto(f"{live_server.url}/display/")
        expect(page.locator("[data-testid=panel-today]")).to_be_visible()
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/display_today_portrait.png")

        # Parent removes it; the tablet's next tap sends it back to pairing.
        parent_page.reload()
        parent_page.once("dialog", lambda dialog: dialog.accept())
        parent_page.locator("[data-testid=display-device][data-name=Kitchen] [data-testid=remove-display]").click()
        expect(parent_page.locator("[data-testid=display-device]")).to_have_count(0)

        page.locator("[data-tab=week]").click()
        expect(page).to_have_url(f"{live_server.url}/display/pair/")
        expect(page.locator("[data-testid=pair-form]")).to_be_visible()
    finally:
        tablet.close()


def _paired_tablet(browser, live_server, account, **settings):
    """A browser context that already holds a paired display's cookie."""
    from display.auth import COOKIE_NAME  # noqa: PLC0415
    from display.models import DisplayDevice  # noqa: PLC0415

    device = DisplayDevice.objects.create(account=account, name="Kitchen", **settings)
    raw = device.pair()
    context = browser.new_context(viewport={"width": 1280, "height": 800}, has_touch=True)
    context.add_cookies([{"name": COOKIE_NAME, "value": raw, "url": live_server.url}])
    return context


def test_uploaded_photos_play_when_idle_and_tap_returns_to_calendar(live_server, browser, make_authenticated_page,
                                                                     tmp_path):
    import datetime  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    parent_page, _user, account = make_authenticated_page(tier="family", username="photo_parent")
    files = []
    for i, color in enumerate([(220, 90, 60), (60, 140, 200)]):
        path = tmp_path / f"photo{i}.jpg"
        Image.new("RGB", (1600, 1000), color).save(path, "JPEG")
        files.append(str(path))

    parent_page.goto(f"{live_server.url}/display/photos/")
    parent_page.set_input_files("[data-testid=photo-upload-form] input[type=file]", files)
    parent_page.get_by_role("button", name="Upload").click()
    expect(parent_page.get_by_text("Added 2 photos.")).to_be_visible()
    expect(parent_page.locator("[data-testid=photo]")).to_have_count(2)
    if SHOTS:
        parent_page.screenshot(path=f"{SHOTS}/photos_manage.png", full_page=True)

    tablet = _paired_tablet(browser, live_server, account, screensaver_minutes=1)
    try:
        page = tablet.new_page()
        page.clock.install(time=datetime.datetime(2026, 12, 13, 15, 0))
        page.goto(f"{live_server.url}/display/")
        saver = page.locator("[data-testid=screensaver]")
        expect(saver).to_be_hidden()

        page.locator("[data-tab=week]").click()
        expect(page.locator("[data-testid=panel-week]")).to_be_visible()
        page.clock.run_for("01:10")
        expect(saver).to_be_visible()
        expect(saver).to_have_attribute("data-mode", "photos")
        expect(page.locator("#saver img.opacity-100")).to_have_count(1)
        expect(page.locator("#saver img.opacity-100")).to_have_attribute("src", re.compile(r"/display/photos/\d+/full\.jpg"))
        if SHOTS:
            page.wait_for_timeout(1500)  # let the cross-fade finish (CSS runs on real time)
            page.screenshot(path=f"{SHOTS}/screensaver.png")

        saver.click()
        expect(saver).to_be_hidden()
        expect(page.locator("[data-testid=panel-today]")).to_be_visible()
        expect(page.locator("[data-tab=today]")).to_have_attribute("aria-selected", "true")
    finally:
        tablet.close()


def test_screen_goes_dark_overnight(live_server, browser, account_factory):
    import datetime  # noqa: PLC0415

    _parent, account = account_factory(tier="family", username="sleepy_parent")
    tablet = _paired_tablet(browser, live_server, account, screensaver_minutes=0,
                            sleep_start=datetime.time(22, 0), sleep_end=datetime.time(6, 0))
    try:
        page = tablet.new_page()
        page.clock.install(time=datetime.datetime(2026, 12, 13, 23, 30))
        page.goto(f"{live_server.url}/display/")
        saver = page.locator("[data-testid=screensaver]")
        page.clock.run_for("01:10")
        expect(saver).to_be_visible()
        expect(saver).to_have_attribute("data-mode", "sleep")
        expect(page.locator("#saver-clock")).to_be_hidden()

        saver.click()  # a tap lights it up...
        expect(saver).to_be_hidden()
        page.clock.run_for("01:10")  # ...for a minute
        expect(saver).to_have_attribute("data-mode", "sleep")
    finally:
        tablet.close()
