"""#374 — one add -> edit -> delete pass per Family-tier-gated module, plus
the Free-tier tasks/shopping modules and the cookbook->shopping integration.

Django TestCases already cover create/update/delete at the view/form level
for every module; none of that exercises real browser rendering, so a
broken template, a hidden submit button, or a broken redirect wouldn't be
caught. Each test here asserts the change is actually visible in the
rendered page after the action, not just a redirect/200 status code.

Every test uses a fresh Family-tier account (make_authenticated_page) —
Family tier includes everything in Free, so it reaches every module here
without hitting the upgrade wall (#308).
"""

import datetime

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.django_db


def _submit(page):
    # Scoped to <main> — the sidebar's own "Sign out" button is also
    # type=submit and present on every page.
    page.locator("main button[type=submit]").click()


def test_vehicle_add_edit_delete(live_server, make_authenticated_page):
    page, _user, _account = make_authenticated_page(tier="family")

    page.goto(f"{live_server.url}/vehicles/add/")
    page.fill("#id_year", "2022")
    page.fill("#id_make", "Toyota")
    page.fill("#id_model", "Camry")
    page.fill("#id_color", "Silver")
    page.fill("#id_license_plate", "ABC-1234")
    page.fill("#id_vin", "1HGCM82633A004352")
    page.fill("#id_current_mileage", "15000")
    page.fill("#id_registration_expiry", "2027-01-01")
    _submit(page)

    # Create redirects to the list, not the new detail page.
    page.wait_for_url(f"{live_server.url}/vehicles/")
    expect(page.get_by_text("2022 Toyota Camry")).to_be_visible()

    page.get_by_role("link", name="View Details").click()
    page.wait_for_url("**/vehicles/*/")

    page.get_by_role("link", name="Edit Vehicle").click()
    page.fill("#id_model", "Corolla")
    _submit(page)
    page.wait_for_url("**/vehicles/*/")
    expect(page.get_by_text("2022 Toyota Corolla")).to_be_visible()

    # Add a service record while we're on the detail page. service_type has
    # no model default, so Django's form adds a blank "---------" choice —
    # pick a real one explicitly or the required field submits empty.
    page.get_by_role("link", name="Add Service Record").click()
    page.locator("#id_service_type").select_option("oil_change")
    page.fill("#id_date", "2026-01-15")
    page.fill("#id_mileage_at_service", "15000")
    page.fill("#id_provider", "Jiffy Lube")
    _submit(page)
    page.wait_for_url("**/vehicles/*/")
    expect(page.get_by_text("Jiffy Lube")).to_be_visible()

    # Both the vehicle itself and its (now one) service record have their
    # own "Delete" link — the vehicle's is the header action, first in the DOM.
    page.get_by_role("link", name="Delete").first.click()
    page.get_by_role("button", name="Delete Vehicle").click()
    page.wait_for_url(f"{live_server.url}/vehicles/")
    expect(page.get_by_text("2022 Toyota Corolla")).not_to_be_visible()


def test_property_add_maintenance_project_complete_delete(live_server, make_authenticated_page):
    page, _user, _account = make_authenticated_page(tier="family")

    page.goto(f"{live_server.url}/property/add/")
    page.fill("#id_name", "Main Street Rental")
    page.fill("#id_address", "123 Main St")
    _submit(page)

    # Create redirects to the list, not the new detail page.
    page.wait_for_url(f"{live_server.url}/property/")
    expect(page.get_by_text("Main Street Rental")).to_be_visible()

    page.get_by_role("link", name="View Maintenance").click()
    page.wait_for_url("**/property/*/")
    property_url = page.url

    page.get_by_role("link", name="Add Project").click()
    page.fill("#id_title", "Replace HVAC filter")
    _submit(page)
    page.wait_for_url(property_url)
    expect(page.get_by_text("Replace HVAC filter")).to_be_visible()

    page.get_by_role("link", name="Edit", exact=True).click()
    page.locator("#id_status").select_option("completed")
    _submit(page)
    page.wait_for_url(property_url)

    # Completed projects move into a collapsed "Completed (N)" <details>
    # section instead of the open-projects list — expand it to confirm the
    # project is still there, not just gone from the page.
    page.get_by_text("Completed (1)").click()
    expect(page.get_by_text("Replace HVAC filter")).to_be_visible()

    page.get_by_role("link", name="Delete", exact=True).click()
    page.get_by_role("button", name="Delete Property").click()
    page.wait_for_url(f"{live_server.url}/property/")
    expect(page.get_by_text("Main Street Rental")).not_to_be_visible()


def test_task_create_change_status_delete(live_server, make_authenticated_page):
    page, _user, _account = make_authenticated_page(tier="free")

    page.goto(f"{live_server.url}/tasks/new/")
    page.fill("#id_title", "Clean the garage")
    _submit(page)

    page.wait_for_url(f"{live_server.url}/tasks/")
    expect(page.get_by_text("Clean the garage")).to_be_visible()

    # Stay on the board: its status-change buttons are HTMX-swapped in
    # place (tasks/partials/task_card.html), unlike the plain-POST ones on
    # the task detail page, which redirect back to the board on submit.
    page.get_by_role("button", name="→ Start").click()
    expect(page.get_by_role("button", name="✓ Done")).to_be_visible()

    page.get_by_role("link", name="Del", exact=True).click()
    page.get_by_role("button", name="Yes, delete").click()
    page.wait_for_url(f"{live_server.url}/tasks/")
    expect(page.get_by_text("Clean the garage")).not_to_be_visible()


def test_task_weekly_repeat_rolls_forward_on_done(live_server, make_authenticated_page):
    """#425 — finishing a weekly task leaves it Completed and puts next
    week's copy in To Do, with the repeat badge."""
    page, _user, _account = make_authenticated_page(tier="free")
    due = datetime.date.today() + datetime.timedelta(days=1)

    page.goto(f"{live_server.url}/tasks/new/")
    page.fill("#id_title", "Take out recycling")
    page.fill("#id_due_date", due.isoformat())
    expect(page.locator("#weekdays-container")).to_be_hidden()
    page.select_option("#id_recurrence", "weekly")
    expect(page.locator("#weekdays-container")).to_be_visible()
    _submit(page)
    page.wait_for_url(f"{live_server.url}/tasks/")

    cards = page.locator("[data-testid=task-card]").filter(has_text="Take out recycling")
    expect(cards).to_have_count(1)
    expect(cards.first.locator("[data-testid=task-repeat-badge]")).to_contain_text("Every week")

    cards.first.get_by_role("button", name="→ Start").click()
    page.locator("[data-testid=task-card][data-status=IN_PROGRESS]").get_by_role("button", name="✓ Done").click()

    expect(cards).to_have_count(2)
    expect(page.locator("[data-testid=task-card][data-status=COMPLETED]").filter(has_text="Take out recycling")).to_have_count(1)
    todo = page.locator("[data-testid=task-card][data-status=TODO]").filter(has_text="Take out recycling")
    expect(todo).to_have_count(1)
    next_due = due + datetime.timedelta(days=7)
    expect(todo).to_contain_text(f"{next_due.day}, {next_due.year}")


def test_shopping_item_add_delete_and_recipe_ingredients_integration(live_server, make_authenticated_page):
    page, _user, _account = make_authenticated_page(tier="free")

    page.goto(f"{live_server.url}/shopping/add/")
    page.fill("#id_name", "Chicken breast")
    page.fill("#id_quantity", "2")
    _submit(page)

    # #431 — saving lands on the item's list (Groceries by default).
    page.wait_for_url(f"{live_server.url}/shopping/lists/*/")
    # "Chicken breast" alone also matches the "Added ... to your list" flash
    # message — match the actual list-row text ("<qty> <name>") instead.
    expect(page.get_by_text("2 Chicken breast")).to_be_visible()

    page.get_by_role("link", name="Del", exact=True).click()
    page.get_by_role("button", name="Remove").click()
    page.wait_for_url(f"{live_server.url}/shopping/lists/*/")
    expect(page.get_by_text("2 Chicken breast")).not_to_be_visible()

    # Recipe -> shopping list integration: adding a recipe's ingredients
    # needs a Family-tier account to reach the cookbook module (#308), so
    # this half of the test runs as its own logged-in account.
    page2, _user2, _account2 = make_authenticated_page(tier="family", username="e2e_user2")

    page2.goto(f"{live_server.url}/cookbook/add/")
    page2.fill("#id_title", "Grandma's Lasagna")
    _submit(page2)
    page2.wait_for_url("**/cookbook/*/")
    recipe_url = page2.url

    page2.get_by_role("link", name="+ Add").first.click()
    page2.fill("#id_name", "All-purpose flour")
    page2.fill("#id_quantity", "2")
    _submit(page2)
    page2.wait_for_url(recipe_url)
    expect(page2.get_by_text("All-purpose flour")).to_be_visible()

    # Adding a recipe's ingredients redirects back to the recipe itself
    # (with a flash message), not to the shopping list — check the list
    # separately.
    page2.get_by_role("button", name="Add to Shopping List").click()
    page2.wait_for_url(recipe_url)
    page2.goto(f"{live_server.url}/shopping/")
    expect(page2.get_by_text("All-purpose flour")).to_be_visible()


def test_lists_packing_checklist_tick_and_reuse(live_server, make_authenticated_page):
    """#431 — make a "Beach trip packing" checklist alongside Groceries,
    tick an item off, then untick everything to reuse the list."""
    page, _user, _account = make_authenticated_page(tier="free")

    page.goto(f"{live_server.url}/shopping/lists/new/")
    page.fill("#id_name", "Beach trip packing")
    page.get_by_label("Checklist (tick items off)").check()
    _submit(page)
    page.wait_for_url(f"{live_server.url}/shopping/lists/*/")

    tabs = page.locator("[data-testid=list-tabs]")
    expect(tabs.get_by_role("link", name="Groceries")).to_be_visible()
    expect(tabs.get_by_role("link", name="Beach trip packing")).to_have_attribute("aria-current", "page")

    page.get_by_role("link", name="+ Add Item").first.click()
    page.fill("#id_name", "Sunscreen")
    _submit(page)
    page.wait_for_url(f"{live_server.url}/shopping/lists/*/")

    row = page.locator("[data-testid=list-item]", has_text="Sunscreen")
    row.get_by_role("checkbox").click()
    expect(row).to_have_attribute("data-checked", "true")

    page.reload()
    page.get_by_role("button", name="Uncheck all").click()
    expect(page.locator("[data-testid=list-item]", has_text="Sunscreen")).to_have_attribute("data-checked", "false")

    # Groceries is untouched.
    tabs.get_by_role("link", name="Groceries").click()
    expect(page.get_by_text("Sunscreen")).not_to_be_visible()


def test_cookbook_recipe_add_ingredient_step_edit_delete(live_server, make_authenticated_page):
    page, _user, _account = make_authenticated_page(tier="family")

    page.goto(f"{live_server.url}/cookbook/add/")
    page.fill("#id_title", "Weeknight Tacos")
    _submit(page)
    page.wait_for_url("**/cookbook/*/")
    recipe_url = page.url

    # Ingredients section's "+ Add" comes before Steps' in the DOM.
    page.get_by_role("link", name="+ Add").first.click()
    page.fill("#id_name", "Ground beef")
    page.fill("#id_quantity", "1")
    _submit(page)
    page.wait_for_url(recipe_url)
    expect(page.get_by_text("Ground beef")).to_be_visible()

    page.get_by_role("link", name="+ Add").last.click()
    page.fill("#id_step_number", "1")
    page.fill("#id_instruction", "Brown the beef.")
    _submit(page)
    page.wait_for_url(recipe_url)
    expect(page.get_by_text("Brown the beef.")).to_be_visible()

    page.get_by_role("link", name="Edit Recipe").click()
    page.fill("#id_title", "Weeknight Beef Tacos")
    _submit(page)
    page.wait_for_url(recipe_url)
    expect(page.get_by_text("Weeknight Beef Tacos")).to_be_visible()

    # The recipe's own "Delete" (header action) and the step's "Delete" both
    # match — the header one is first in the DOM.
    page.get_by_role("link", name="Delete", exact=True).first.click()
    page.get_by_role("button", name="Yes, delete").click()
    page.wait_for_url(f"{live_server.url}/cookbook/")
    expect(page.get_by_text("Weeknight Beef Tacos")).not_to_be_visible()


def test_vacation_add_expense_reservation_delete(live_server, make_authenticated_page):
    page, _user, _account = make_authenticated_page(tier="family")

    page.goto(f"{live_server.url}/vacations/new/")
    page.fill("#id_name", "Summer Beach Trip 2026")
    page.fill("#id_destination", "Outer Banks, NC")
    page.fill("#id_start_date", "2026-07-01")
    page.fill("#id_end_date", "2026-07-08")
    _submit(page)

    # Create redirects to the list, not the new detail page.
    page.wait_for_url(f"{live_server.url}/vacations/")
    expect(page.get_by_text("Summer Beach Trip 2026")).to_be_visible()

    page.get_by_role("link", name="View Trip →").click()
    page.wait_for_url("**/vacations/*/")
    vacation_url = page.url

    # category/type have no model default (unlike vehicles.service_type,
    # every other choice field seen in this suite does), so the form adds a
    # blank "---------" choice — pick a real one or the required field
    # submits empty.
    page.get_by_role("button", name="Expenses").click()
    page.get_by_role("link", name="+ Add Expense").click()
    page.locator("#id_category").select_option("HOTEL")
    page.fill("#id_date", "2026-07-02")
    page.fill("#id_description", "Hotel night 1")
    page.fill("#id_amount", "150.00")
    page.fill("#id_paid_by", "Mom")
    _submit(page)
    # Expense/reservation creates redirect straight to the right tab.
    page.wait_for_url(f"{vacation_url}?tab=expenses")
    expect(page.get_by_text("Hotel night 1")).to_be_visible()

    page.get_by_role("button", name="Reservations").click()
    page.get_by_role("link", name="+ Add Reservation").click()
    page.locator("#id_type").select_option("HOTEL")
    page.fill("#id_provider", "Delta")
    page.fill("#id_confirmation_number", "ABC123")
    page.fill("#id_departure_time", "2026-07-01T15:00")
    page.fill("#id_arrival_time", "2026-07-01T18:00")
    _submit(page)
    page.wait_for_url(f"{vacation_url}?tab=reservations")
    expect(page.get_by_text("Delta")).to_be_visible()

    # #470 — clicking anywhere on the card opens the reservation.
    page.locator("[data-testid=reservation-card]").click(position={"x": 400, "y": 30})
    page.wait_for_url("**/vacations/reservations/*/")
    expect(page.locator("[data-testid=confirmation-number]")).to_have_text("ABC123")
    expect(page.locator("[data-testid=reservation-edit]")).to_be_visible()
    page.get_by_role("link", name="← Summer Beach Trip 2026").click()
    page.wait_for_url(f"{vacation_url}?tab=reservations")

    # The trip's own "Delete" (header action) is first in the DOM, ahead of
    # the expense/reservation rows' own "Delete" links.
    page.get_by_role("link", name="Delete", exact=True).first.click()
    page.get_by_role("button", name="Yes, Delete Trip").click()
    page.wait_for_url(f"{live_server.url}/vacations/")
    expect(page.get_by_text("Summer Beach Trip 2026")).not_to_be_visible()


def test_calendar_add_event_appears_on_calendar_delete(live_server, make_authenticated_page):
    page, _user, _account = make_authenticated_page(tier="family")

    title = "Family Game Night"
    today = datetime.date.today()
    start = f"{today.isoformat()}T18:00"
    end = f"{today.isoformat()}T20:00"

    page.goto(f"{live_server.url}/calendar/event/add/")
    page.fill("#id_title", title)
    page.fill("#id_start", start)
    page.fill("#id_end", end)
    _submit(page)

    page.wait_for_url(f"{live_server.url}/calendar/")
    expect(page.locator(".fc-event-title", has_text=title)).to_be_visible()

    page.locator(".fc-event-title", has_text=title).click()
    page.get_by_role("link", name="Delete").click()
    page.get_by_role("button", name="Delete Event").click()
    page.wait_for_url(f"{live_server.url}/calendar/")
    expect(page.locator(".fc-event-title", has_text=title)).not_to_be_visible()


def test_calendar_member_filter_chip_hides_and_remembers(live_server, make_authenticated_page):
    """#427 — an event for one member hides when their chip is toggled off,
    stays hidden after a reload, and returns when toggled back on."""
    from core.models import FamilyMember  # noqa: PLC0415

    page, _user, account = make_authenticated_page(tier="family")
    kid = FamilyMember.objects.create(account=account, name="Maya", is_kid=True)
    today = datetime.date.today()

    page.goto(f"{live_server.url}/calendar/event/add/")
    page.fill("#id_title", "Maya piano lesson")
    page.fill("#id_start", f"{today.isoformat()}T16:00")
    page.fill("#id_end", f"{today.isoformat()}T17:00")
    page.locator("#members-field label", has_text="Maya").locator("input").check()
    _submit(page)
    page.wait_for_url(f"{live_server.url}/calendar/")

    event = page.locator(".fc-event-title", has_text="Maya piano lesson")
    chip = page.locator(f'[data-member-filter="{kid.pk}"]')
    expect(event).to_be_visible()

    chip.click()
    expect(chip).to_have_attribute("aria-pressed", "false")
    expect(event).not_to_be_visible()

    page.reload()
    expect(page.locator(f'[data-member-filter="{kid.pk}"]')).to_have_attribute("aria-pressed", "false")
    expect(page.locator(".fc-daygrid-day").first).to_be_visible()
    expect(event).not_to_be_visible()

    page.locator(f'[data-member-filter="{kid.pk}"]').click()
    expect(event).to_be_visible()


def test_calendar_repeating_event_delete_one_then_all(live_server, make_authenticated_page):
    """#424 — a daily series shows one entry per day; deleting "This event"
    from one occurrence removes only that day, "All events" removes the rest."""
    page, _user, _account = make_authenticated_page(tier="family")

    title = "Morning Walk"
    today = datetime.date.today()
    window = (
        f"{live_server.url}/calendar/events.json"
        f"?start={today.isoformat()}T00:00:00&end={(today + datetime.timedelta(days=5)).isoformat()}T00:00:00"
    )

    def occurrences():
        return [e for e in page.request.get(window).json() if e["title"] == title]

    page.goto(f"{live_server.url}/calendar/event/add/")
    page.fill("#id_title", title)
    page.fill("#id_start", f"{today.isoformat()}T12:00")
    page.fill("#id_end", f"{today.isoformat()}T12:30")
    page.select_option("#id_recurrence", "daily")
    page.check("input[name=ends][value=after]")
    page.fill("#id_recurrence_count", "3")
    _submit(page)
    page.wait_for_url(f"{live_server.url}/calendar/")
    assert len(occurrences()) == 3

    page.locator(".fc-event-title", has_text=title).first.click()
    expect(page.get_by_text("Daily, 3 times")).to_be_visible()
    page.get_by_role("link", name="Delete").click()
    page.check("input[name=scope][value=one]")
    page.get_by_role("button", name="Delete Event").click()
    page.wait_for_url(f"{live_server.url}/calendar/")
    assert len(occurrences()) == 2

    page.locator(".fc-event-title", has_text=title).first.click()
    page.get_by_role("link", name="Delete").click()
    page.check("input[name=scope][value=all]")
    page.get_by_role("button", name="Delete Event").click()
    page.wait_for_url(f"{live_server.url}/calendar/")
    assert occurrences() == []


def test_help_link_opens_page_help_and_whats_new(live_server, make_authenticated_page):
    """#459 — the ? next to a page title opens that section's help, and
    What's New is reachable from the Help Center."""
    page, _user, _account = make_authenticated_page(tier="free")

    page.goto(f"{live_server.url}/tasks/")
    page.locator("[data-testid=page-help-link]").click()
    page.wait_for_url(f"{live_server.url}/help/tasks/")
    expect(page.locator("[data-testid=help-article]")).to_contain_text("Repeating tasks")

    page.locator("[data-testid=sidebar-help]").click()
    page.wait_for_url(f"{live_server.url}/help/")
    page.get_by_role("link", name="See all updates").click()
    page.wait_for_url(f"{live_server.url}/help/whats-new/")
    expect(page.locator("[data-testid=whats-new-entry]").first).to_be_visible()
