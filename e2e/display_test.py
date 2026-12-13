"""#432 — wall display in a real browser: a parent adds a display, a tablet
pairs with the code, ticks off a chore and a list item, and is signed out
once the parent removes it."""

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
