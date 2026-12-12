"""Dashboard summary of today's chores and routines."""

from django.test import TestCase
from django.urls import reverse

from core.models import FamilyAccount

from .models import ChoreCompletion, Routine, RoutineStep, RoutineStepCompletion
from .tests import TODAY, ChoreFamilyMixin


class DashboardChoresTest(ChoreFamilyMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.feed = self.chore("Feed dog", self.sam, emoji="🐶")
        self.bed = self.chore("Make bed", self.sam)
        self.bedtime = Routine.objects.create(account=self.account, member=self.ava, title="Bedtime",
                                              time_of_day="evening")
        self.steps = [RoutineStep.objects.create(routine=self.bedtime, title=t, sort_order=i)
                      for i, t in enumerate(["Bath", "Teeth"])]

    def dashboard(self):
        return self.client.get(reverse("core:dashboard"))

    def test_shows_each_members_chores_and_routines(self):
        ChoreCompletion.objects.create(chore=self.bed, member=self.sam, date=TODAY())
        RoutineStepCompletion.objects.create(step=self.steps[0], date=TODAY())
        response = self.dashboard()
        rows = {r["member"].name: r for r in response.context["chores_today"]}
        self.assertEqual(list(rows), ["Sam", "Ava"])
        self.assertEqual((rows["Sam"]["chores_done"], rows["Sam"]["chores_total"]), (1, 2))
        self.assertEqual(rows["Sam"]["todo"], [self.feed])
        self.assertEqual([(r["done"], r["total"]) for r in rows["Ava"]["routines"]], [(1, 2)])
        self.assertContains(response, 'data-testid="dashboard-chores"')
        self.assertContains(response, "1 of 2 chores done")
        self.assertContains(response, "🐶 Feed dog")
        self.assertContains(response, "Bedtime\n                  1/2")

    def test_all_done(self):
        for chore in (self.feed, self.bed):
            ChoreCompletion.objects.create(chore=chore, member=self.sam, date=TODAY())
        rows = {r["member"].name: r for r in self.dashboard().context["chores_today"]}
        self.assertTrue(rows["Sam"]["all_done"])
        self.assertFalse(rows["Ava"]["all_done"])
        for step in self.steps:
            RoutineStepCompletion.objects.create(step=step, date=TODAY())
        response = self.dashboard()
        self.assertTrue(all(r["all_done"] for r in response.context["chores_today"]))
        self.assertContains(response, "🎉 All done", count=2)

    def test_hidden_without_chores_or_on_free_plan(self):
        self.feed.delete()
        self.bed.delete()
        self.bedtime.delete()
        self.assertNotContains(self.dashboard(), 'data-testid="dashboard-chores"')
        self.chore("Feed dog", self.sam)
        FamilyAccount.objects.filter(pk=self.account.pk).update(tier=FamilyAccount.TIER_FREE)
        response = self.dashboard()
        self.assertEqual(response.context["chores_today"], [])
        self.assertNotContains(response, 'data-testid="dashboard-chores"')

    def test_paused_and_off_day_items_left_out(self):
        self.bedtime.weekdays = ["mon"] if TODAY().weekday() != 0 else ["tue"]
        self.bedtime.save()
        self.bed.is_active = False
        self.bed.save()
        rows = {r["member"].name: r for r in self.dashboard().context["chores_today"]}
        self.assertEqual(list(rows), ["Sam"])
        self.assertEqual(rows["Sam"]["chores_total"], 1)
