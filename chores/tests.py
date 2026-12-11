"""#428 — chore chart."""

import datetime
import io
import zipfile

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import FamilyAccount, FamilyMember, FamilyMembership
from school.models import Student

from .models import Chore, ChoreCompletion

User = get_user_model()
TODAY = timezone.localdate
DAY = datetime.timedelta(days=1)


class ChoreScheduleTest(TestCase):
    def _chore(self, **kw):
        return Chore(title="x", start_date=datetime.date(2026, 12, 7), **kw)  # a Monday

    def test_daily(self):
        chore = self._chore()
        self.assertFalse(chore.is_due_on(datetime.date(2026, 12, 6)))
        self.assertTrue(chore.is_due_on(datetime.date(2026, 12, 7)))
        self.assertTrue(chore.is_due_on(datetime.date(2027, 3, 1)))
        self.assertEqual(chore.schedule_label, "Every day")

    def test_weekly_days(self):
        chore = self._chore(repeat="weekly", weekdays=["mon", "wed"])
        self.assertTrue(chore.is_due_on(datetime.date(2026, 12, 9)))  # Wed
        self.assertFalse(chore.is_due_on(datetime.date(2026, 12, 10)))  # Thu
        self.assertEqual(chore.schedule_label, "Mon, Wed")
        self.assertEqual(self._chore(repeat="weekly", weekdays=["sat", "sun"]).schedule_label, "Weekends")

    def test_once_end_date_and_paused(self):
        once = self._chore(repeat="once")
        self.assertTrue(once.is_due_on(datetime.date(2026, 12, 7)))
        self.assertFalse(once.is_due_on(datetime.date(2026, 12, 8)))
        ending = self._chore(end_date=datetime.date(2026, 12, 8))
        self.assertTrue(ending.is_due_on(datetime.date(2026, 12, 8)))
        self.assertFalse(ending.is_due_on(datetime.date(2026, 12, 9)))
        self.assertFalse(self._chore(is_active=False).is_due_on(datetime.date(2026, 12, 7)))


class ChoreFamilyMixin:
    def setUp(self):
        self.parent = User.objects.create_user(username="ch_parent", password="pass")
        self.account = FamilyAccount.objects.create(
            name="Chore Fam", slug="chore-fam", owner=self.parent, tier=FamilyAccount.TIER_FAMILY,
            onboarding_complete=True,
        )
        FamilyMembership.objects.create(account=self.account, user=self.parent, role="owner")
        self.kid = User.objects.create_user(username="ch_sam", password="pass")
        sam = Student.objects.create(account=self.account, name="Sam")
        sam.member.user = self.kid
        sam.member.save(update_fields=["user"])
        FamilyMembership.objects.create(account=self.account, user=self.kid, role="student")
        self.sam = sam.member
        self.ava = FamilyMember.objects.create(account=self.account, name="Ava", is_kid=True)
        self.client.force_login(self.parent)

    def chore(self, title, *members, **kw):
        chore = Chore.objects.create(account=self.account, title=title, start_date=TODAY() - 7 * DAY, **kw)
        chore.assignees.set(members)
        return chore

    def tick(self, chore, member, day=None, done=True, htmx=False, **extra):
        data = {"member": member.pk, "date": (day or TODAY()).isoformat(), "done": "1" if done else "0", **extra}
        headers = {"HTTP_HX_REQUEST": "true"} if htmx else {}
        return self.client.post(reverse("chores:toggle", args=[chore.pk]), data, **headers)


class ParentChoreFlowTest(ChoreFamilyMixin, TestCase):
    def test_feed_dog_daily_for_sam_shows_every_day_and_ticks_off(self):
        """#428 acceptance."""
        response = self.client.post(reverse("chores:chore_create"), {
            "title": "Feed dog", "emoji": "🐶", "assignees": [self.sam.pk], "repeat": "daily",
            "start_date": TODAY().isoformat(), "is_active": "on",
        })
        self.assertRedirects(response, reverse("chores:manage"))
        chore = Chore.objects.get(title="Feed dog")
        self.assertEqual(chore.account, self.account)

        for day in (TODAY(), TODAY() + DAY, TODAY() + 5 * DAY):
            page = self.client.get(reverse("chores:chart"), {"date": day.isoformat()})
            self.assertContains(page, 'data-member="Sam"')
            self.assertContains(page, "Feed dog")

        self.tick(chore, self.sam)
        self.assertTrue(ChoreCompletion.objects.filter(chore=chore, member=self.sam, date=TODAY()).exists())
        page = self.client.get(reverse("chores:chart"))
        self.assertContains(page, "All done!")

        history = self.client.get(reverse("chores:history"))
        self.assertContains(history, "Feed dog")
        self.assertContains(history, "ticked by")  # a parent did it for Sam

        self.tick(chore, self.sam, done=False)
        self.assertFalse(ChoreCompletion.objects.filter(chore=chore).exists())

    def test_several_people_tick_separately_and_htmx_returns_column(self):
        chore = self.chore("Tidy room", self.sam, self.ava)
        response = self.tick(chore, self.ava, htmx=True)
        self.assertContains(response, 'data-member="Ava"')
        self.assertContains(response, "All done!")
        self.assertEqual(ChoreCompletion.objects.filter(chore=chore).count(), 1)
        page = self.client.get(reverse("chores:chart"))
        self.assertContains(page, "0 of 1 done")  # Sam still to do

        cell = self.tick(chore, self.sam, htmx=True, size="cell")
        self.assertContains(cell, 'data-testid="week-tick"')

    def test_parent_fixes_past_days_but_not_future_or_off_days(self):
        chore = self.chore("Trash", self.sam, repeat="weekly", weekdays=[["mon", "tue", "wed", "thu", "fri", "sat", "sun"][TODAY().weekday()]])
        self.assertEqual(self.tick(chore, self.sam, day=TODAY() - 7 * DAY).status_code, 302)
        self.assertEqual(self.tick(chore, self.sam, day=TODAY() + 7 * DAY).status_code, 403)
        self.assertEqual(self.tick(chore, self.sam, day=TODAY() - DAY).status_code, 404)  # not due that day
        self.assertEqual(ChoreCompletion.objects.count(), 1)

    def test_week_view_and_paused_chores(self):
        self.chore("Dishes", self.ava)
        self.chore("Old chore", self.ava, is_active=False)
        page = self.client.get(reverse("chores:week"))
        self.assertContains(page, 'data-testid="chore-week"')
        self.assertContains(page, "Dishes")
        self.assertNotContains(page, "Old chore")
        self.assertContains(self.client.get(reverse("chores:manage")), "(paused)")

    def test_form_rules(self):
        url = reverse("chores:chore_create")
        base = {"title": "Walk", "assignees": [self.ava.pk], "start_date": TODAY().isoformat(), "is_active": "on"}
        self.client.post(url, {**base, "repeat": "weekly"})
        self.assertEqual(Chore.objects.get(title="Walk").weekdays,
                         [["mon", "tue", "wed", "thu", "fri", "sat", "sun"][TODAY().weekday()]])
        bad = self.client.post(url, {**base, "title": "Bad", "repeat": "daily", "end_date": (TODAY() - DAY).isoformat()})
        self.assertContains(bad, "can&#x27;t be before")
        none = self.client.post(url, {**base, "title": "Nobody", "assignees": [], "repeat": "daily"})
        self.assertEqual(none.status_code, 200)
        self.assertFalse(Chore.objects.filter(title__in=["Bad", "Nobody"]).exists())

    def test_edit_and_delete(self):
        chore = self.chore("Feed cat", self.ava)
        self.client.post(reverse("chores:chore_update", args=[chore.pk]), {
            "title": "Feed the cat", "assignees": [self.ava.pk, self.sam.pk], "repeat": "daily",
            "start_date": chore.start_date.isoformat(), "is_active": "on",
        })
        chore.refresh_from_db()
        self.assertEqual((chore.title, chore.assignees.count()), ("Feed the cat", 2))
        self.client.post(reverse("chores:chore_delete", args=[chore.pk]))
        self.assertFalse(Chore.objects.filter(pk=chore.pk).exists())

    def test_other_family_cannot_touch_chores(self):
        chore = self.chore("Ours", self.ava)
        stranger = User.objects.create_user(username="ch_stranger", password="pass")
        other = FamilyAccount.objects.create(name="Other", slug="ch-other", owner=stranger, tier="family",
                                             onboarding_complete=True)
        FamilyMembership.objects.create(account=other, user=stranger, role="owner")
        self.client.force_login(stranger)
        self.assertEqual(self.tick(chore, self.ava).status_code, 404)
        self.assertEqual(self.client.get(reverse("chores:chore_update", args=[chore.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("chores:chart")), "Ours")

    def test_free_plan_goes_to_upgrade(self):
        chore = self.chore("Paid", self.ava)
        self.account.tier = FamilyAccount.TIER_FREE
        self.account.save()
        self.assertRedirects(self.client.get(reverse("chores:chart")), reverse("core:upgrade_required"),
                             fetch_redirect_response=False)
        self.assertRedirects(self.tick(chore, self.ava), reverse("core:upgrade_required"), fetch_redirect_response=False)

    def test_sidebar_link_and_export(self):
        self.chore("Exported", self.ava)
        self.assertContains(self.client.get(reverse("core:dashboard")), 'data-testid="sidebar-chores"')
        export = self.client.get(reverse("core:data_export"))
        names = zipfile.ZipFile(io.BytesIO(export.content)).namelist()
        self.assertIn("chores.csv", names)
        self.assertIn("chore_completions.csv", names)
        self.assertIn("stars.csv", names)


class KidChoreTest(ChoreFamilyMixin, TestCase):
    """#428 / #448 acceptance: a kid ticks off their own chore, but can't
    edit or delete it, and can't tick off a sibling's."""

    def setUp(self):
        super().setUp()
        self.own = self.chore("Make bed", self.sam)
        self.siblings = self.chore("Feed fish", self.ava)
        self.client.force_login(self.kid)

    def test_kid_sees_whole_chart_with_own_tickable_only(self):
        page = self.client.get(reverse("chores:chart"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'data-testid="sidebar-chores"')
        self.assertContains(page, "Feed fish")  # sibling visible
        self.assertContains(page, 'data-locked="true"', count=1)  # ...but locked
        self.assertNotContains(page, "+ Add Chore")
        self.assertNotContains(page, reverse("chores:manage"))

    def test_kid_ticks_own_today(self):
        self.assertEqual(self.tick(self.own, self.sam).status_code, 302)
        completion = ChoreCompletion.objects.get(chore=self.own, member=self.sam)
        self.assertEqual(completion.completed_by, self.kid)

    def test_kid_cannot_tick_sibling_or_other_days(self):
        self.assertEqual(self.tick(self.siblings, self.ava).status_code, 403)
        self.assertEqual(self.tick(self.own, self.sam, day=TODAY() - DAY).status_code, 403)
        self.assertFalse(ChoreCompletion.objects.exists())

    def test_kid_cannot_manage_or_see_history(self):
        agenda = reverse("school:my_agenda")
        for method, url in [
            ("get", reverse("chores:manage")),
            ("get", reverse("chores:chore_create")),
            ("post", reverse("chores:chore_update", args=[self.own.pk])),
            ("post", reverse("chores:chore_delete", args=[self.own.pk])),
            ("get", reverse("chores:history")),
        ]:
            with self.subTest(url=url):
                self.assertRedirects(getattr(self.client, method)(url), agenda, fetch_redirect_response=False)
        self.assertTrue(Chore.objects.filter(pk=self.own.pk, title="Make bed").exists())

    def test_week_view_locks_everything_but_today_own(self):
        page = self.client.get(reverse("chores:week"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'data-testid="week-tick"', count=1)
