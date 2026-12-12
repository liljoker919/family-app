"""#428 — chore chart in a real browser: a parent adds a chore through the
form and ticks it off; a kid ticks off their own but not a sibling's."""

import datetime

import pytest
from django.utils import timezone
from playwright.sync_api import expect

from e2e.helpers import login_as

pytestmark = pytest.mark.django_db

SHOTS = None  # set to a folder path to save screenshots while developing


def _kid(account, name, username):
    from core.models import FamilyMembership  # noqa: PLC0415
    from django.contrib.auth import get_user_model  # noqa: PLC0415
    from school.models import Student  # noqa: PLC0415

    user = get_user_model().objects.create_user(username=username, password="SuperSecret123!")
    student = Student.objects.create(account=account, name=name)
    student.member.user = user
    student.member.save(update_fields=["user"])
    FamilyMembership.objects.create(account=account, user=user, role="student")
    return user, student.member


def test_parent_adds_daily_chore_and_ticks_it_off(live_server, make_authenticated_page):
    from core.models import FamilyMember  # noqa: PLC0415

    page, _user, account = make_authenticated_page(tier="family", username="chore_parent")
    FamilyMember.objects.create(account=account, name="Sam", is_kid=True, emoji="🦖", color="#16a34a")

    page.goto(f"{live_server.url}/chores/")
    page.get_by_role("link", name="+ Add Chore").first.click()
    page.fill("#id_title", "Feed dog")
    page.fill("#id_emoji", "🐶")
    page.locator("#assignees-field label", has_text="Sam").locator("input").check()
    page.check("input[name=repeat][value=daily]")
    page.locator("main button[type=submit]").click()
    page.wait_for_url(f"{live_server.url}/chores/manage/")
    expect(page.locator("[data-testid=chore-row]")).to_contain_text("Every day · 1 ⭐ · Sam")

    page.get_by_role("link", name="Back to chart").click()
    column = page.locator("[data-testid=chore-column][data-member=Sam]")
    expect(column).to_contain_text("0 of 1 done")
    column.locator("[data-testid=chore-tick]").click()
    expect(column).to_contain_text("All done!")
    expect(column.locator("[data-testid=chore-tick]")).to_have_attribute("data-done", "true")
    if SHOTS:
        page.screenshot(path=f"{SHOTS}/chores_day.png", full_page=True)

    # Tomorrow it's back, unticked.
    tomorrow = (timezone.localdate() + datetime.timedelta(days=1)).isoformat()
    page.goto(f"{live_server.url}/chores/?date={tomorrow}")
    expect(page.locator("[data-testid=chore-column][data-member=Sam]")).to_contain_text("0 of 1 done")

    page.get_by_role("link", name="Week").click()
    expect(page.locator("[data-testid=chore-week]")).to_contain_text("Feed dog")
    if SHOTS:
        page.screenshot(path=f"{SHOTS}/chores_week.png", full_page=True)


def test_kid_ticks_own_chore_but_not_siblings(live_server, browser, account_factory):
    from chores.models import Chore, ChoreCompletion  # noqa: PLC0415
    from core.models import FamilyMember  # noqa: PLC0415

    _parent, account = account_factory(tier="family", username="chore_fam")
    kid_user, sam = _kid(account, "Sam", "chore_sam")
    ava = FamilyMember.objects.create(account=account, name="Ava", is_kid=True)
    for title, member in [("Make bed", sam), ("Feed fish", ava)]:
        chore = Chore.objects.create(account=account, title=title, start_date=timezone.localdate())
        chore.assignees.set([member])

    context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        login_as(context, live_server, kid_user)
        page = context.new_page()
        page.goto(f"{live_server.url}/school/agenda/")
        page.locator("[data-testid=menu-button]").click()
        page.locator("[data-testid=sidebar-chores]").click()
        page.wait_for_url(f"{live_server.url}/chores/")

        fish = page.locator("[data-testid=chore-column][data-member=Ava] [data-testid=chore-tick]")
        expect(fish).to_have_attribute("data-locked", "true")
        mine = page.locator("[data-testid=chore-column][data-member=Sam] [data-testid=chore-tick]")
        mine.click()
        expect(page.locator("[data-testid=chore-column][data-member=Sam]")).to_contain_text("All done!")
        expect(page.get_by_role("link", name="+ Add Chore")).to_have_count(0)
        assert page.evaluate("document.documentElement.scrollWidth") <= 390
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/chores_kid_phone.png", full_page=True)

        assert ChoreCompletion.objects.filter(member=sam).count() == 1
        assert not ChoreCompletion.objects.filter(member=ava).exists()
    finally:
        context.close()


def test_kid_asks_for_reward_and_parent_approves(live_server, browser, account_factory):
    """#430 — stars only leave the balance once a parent approves."""
    from chores.models import Chore, Reward, StarEntry  # noqa: PLC0415

    parent, account = account_factory(tier="family", username="star_parent")
    kid_user, sam = _kid(account, "Sam", "star_sam")
    chore = Chore.objects.create(account=account, title="Dishes", stars=2, start_date=timezone.localdate())
    chore.assignees.set([sam])
    StarEntry.objects.create(account=account, member=sam, amount=8, kind="adjust")
    Reward.objects.create(account=account, title="Pick the movie", emoji="🍿", cost=10)

    kid_ctx = browser.new_context()
    parent_ctx = browser.new_context()
    try:
        login_as(kid_ctx, live_server, kid_user)
        kid = kid_ctx.new_page()
        kid.goto(f"{live_server.url}/chores/")
        kid.locator("[data-testid=chore-column][data-member=Sam] [data-testid=chore-tick]").click()
        expect(kid.locator("[data-testid=column-stars]")).to_have_text("⭐ 10")

        kid.locator("[data-testid=chores-stars-tab]").click()
        kid.wait_for_url(f"{live_server.url}/chores/stars/")
        kid.locator("[data-reward='Pick the movie']").get_by_role("button", name="Ask for it").click()
        expect(kid.locator("[data-testid=pending-request]")).to_contain_text("Pick the movie")
        expect(kid.locator("[data-member=Sam] [data-testid=star-balance]")).to_have_text("⭐ 10")  # held, not spent

        login_as(parent_ctx, live_server, parent)
        dad = parent_ctx.new_page()
        dad.goto(f"{live_server.url}/chores/stars/")
        dad.locator("[data-testid=pending-request]").get_by_role("button", name="Approve").click()
        expect(dad.locator("[data-testid=pending-requests]")).to_have_count(0)
        expect(dad.locator("[data-member=Sam] [data-testid=star-balance]")).to_have_text("⭐ 0")
        expect(dad.locator("[data-testid=star-ledger]")).to_contain_text("Pick the movie")
        if SHOTS:
            dad.screenshot(path=f"{SHOTS}/stars_parent.png", full_page=True)
        assert StarEntry.balance(sam) == 0
    finally:
        kid_ctx.close()
        parent_ctx.close()


def test_kid_bedtime_routine_ticks_to_celebration(live_server, browser, account_factory):
    """#429 — a parent types a 4-step bedtime routine; the kid ticks their
    own steps (not a sibling's) and gets the celebration."""
    from chores.models import Routine, RoutineStep  # noqa: PLC0415
    from core.models import FamilyMember  # noqa: PLC0415

    parent, account = account_factory(tier="family", username="routine_fam")
    kid_user, _sam = _kid(account, "Sam", "routine_sam")
    ava = FamilyMember.objects.create(account=account, name="Ava", is_kid=True)
    avas = Routine.objects.create(account=account, member=ava, title="Ava bedtime", time_of_day="evening")
    RoutineStep.objects.create(routine=avas, title="Teeth")

    context = browser.new_context()
    try:
        login_as(context, live_server, parent)
        page = context.new_page()
        page.goto(f"{live_server.url}/chores/routines/manage/new/")
        page.fill("#id_title", "Bedtime")
        page.locator("label", has_text="Sam").locator("input[name=member]").check()
        page.check("input[name=time_of_day][value=evening]")
        page.fill("#id_steps", "🛁 Bath\n🪥 Brush teeth\n👕 Pajamas\n📖 Story")
        page.locator("main button[type=submit]").click()
        page.wait_for_url(f"{live_server.url}/chores/routines/manage/")
        expect(page.locator("[data-testid=routine-row]", has_text="Sam")).to_contain_text("4 steps")
    finally:
        context.close()

    context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    try:
        login_as(context, live_server, kid_user)
        page = context.new_page()
        page.goto(f"{live_server.url}/chores/routines/?period=evening")
        theirs = page.locator("[data-testid=routine-card][data-member=Ava]")
        expect(theirs.locator("[data-testid=step-tick]")).to_have_attribute("data-locked", "true")
        mine = page.locator("[data-testid=routine-card][data-member=Sam]")
        expect(mine).to_contain_text("0 of 4 done")
        # Wait for each HTMX swap before the next tap, or a fast second tap can
        # land on the step that's still being ticked (flaked nightly 2026-12-11).
        for done in range(1, 5):
            mine.locator("[data-testid=step-tick][data-done=false]").first.click()
            expect(mine.locator("[data-testid=step-tick][data-done=true]")).to_have_count(done)
        expect(mine.locator("[data-testid=routine-celebration]")).to_contain_text("Great job, Sam!")
        if SHOTS:
            page.screenshot(path=f"{SHOTS}/routines.png", full_page=True)
    finally:
        context.close()
