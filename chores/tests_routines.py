"""#429 — kid routines."""

import datetime
import io
import zipfile
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import FamilyAccount

from .forms import RoutineForm, parse_steps
from .models import Routine, RoutineStep, RoutineStepCompletion
from .tests import ChoreFamilyMixin

User = get_user_model()
_real_localdate = timezone.localdate


def on_day(day):
    """Pretend today is `day` (only for bare timezone.localdate() calls)."""
    return mock.patch.object(timezone, "localdate", lambda *a, **k: _real_localdate(*a, **k) if a or k else day)


def at_period(period):
    return mock.patch.object(Routine, "period_at", classmethod(lambda cls, when: period))


class RoutineRulesTest(TestCase):
    def test_period_at(self):
        tz = timezone.get_current_timezone()
        def at(h, m=0):
            return Routine.period_at(datetime.datetime(2026, 12, 10, h, m, tzinfo=tz))
        self.assertEqual(at(6), "morning")
        self.assertEqual(at(10, 59), "morning")
        self.assertEqual(at(11), "afternoon")
        self.assertEqual(at(16, 59), "afternoon")
        self.assertEqual(at(17), "evening")
        self.assertEqual(at(23, 30), "evening")

    def test_weekdays_and_labels(self):
        every = Routine(title="x")
        self.assertTrue(every.is_due_on(datetime.date(2026, 12, 12)))
        self.assertEqual(every.schedule_label, "Every day")
        school = Routine(title="x", weekdays=["mon", "tue", "wed", "thu", "fri"])
        self.assertTrue(school.is_due_on(datetime.date(2026, 12, 11)))  # Fri
        self.assertFalse(school.is_due_on(datetime.date(2026, 12, 12)))  # Sat
        self.assertEqual(school.schedule_label, "School days")
        self.assertFalse(Routine(title="x", is_active=False).is_due_on(datetime.date(2026, 12, 11)))

    def test_parse_steps(self):
        self.assertEqual(
            parse_steps("🛁 Bath\n\n- 🪥 Brush teeth\nPajamas on\n  📖  Story time \n2 books"),
            [("🛁", "Bath"), ("🪥", "Brush teeth"), ("", "Pajamas on"), ("📖", "Story time"), ("", "2 books")],
        )
        self.assertEqual(parse_steps("🦷"), [("", "🦷")])  # an emoji alone is the title


class RoutineFlowTest(ChoreFamilyMixin, TestCase):
    def bedtime(self, member=None, **kw):
        routine = Routine.objects.create(account=self.account, member=member or self.sam, title="Bedtime",
                                         time_of_day="evening", **kw)
        for i, title in enumerate(["Bath", "Brush teeth", "Pajamas", "Story"]):
            RoutineStep.objects.create(routine=routine, title=title, sort_order=i)
        return routine

    def tick(self, step, done=True, htmx=False):
        headers = {"HTTP_HX_REQUEST": "true"} if htmx else {}
        return self.client.post(reverse("chores:toggle_step", args=[step.pk]), {"done": "1" if done else "0"},
                                **headers)

    def test_bedtime_routine_shows_each_evening_and_resets_next_day(self):
        """#429 acceptance: a 4-step bedtime routine appears for a kid each
        evening and resets the next day."""
        routine = self.bedtime()
        steps = list(routine.steps.all())
        self.client.force_login(self.kid)
        today = timezone.localdate()

        with at_period("evening"):
            page = self.client.get(reverse("chores:routines"))
        self.assertEqual(page.status_code, 200)
        self.assertEqual([c["routine"] for c in page.context["cards"]], [routine])
        self.assertEqual(page.context["cards"][0]["total"], 4)
        with at_period("morning"):
            self.assertEqual(self.client.get(reverse("chores:routines")).context["cards"], [])

        for step in steps:
            self.assertEqual(self.tick(step).status_code, 302)
        with at_period("evening"):
            card = self.client.get(reverse("chores:routines")).context["cards"][0]
        self.assertTrue(card["all_done"])

        with on_day(today + datetime.timedelta(days=1)), at_period("evening"):
            card = self.client.get(reverse("chores:routines")).context["cards"][0]
        self.assertEqual(card["done_count"], 0)
        self.assertFalse(card["all_done"])
        self.assertEqual(RoutineStepCompletion.objects.filter(date=today).count(), 4)

    def test_period_param_and_weekday_filter(self):
        self.bedtime()
        weekend = Routine.objects.create(account=self.account, member=self.sam, title="Sat chores",
                                         time_of_day="morning", weekdays=["sat"])
        RoutineStep.objects.create(routine=weekend, title="Bed")
        saturday = datetime.date(2026, 12, 12)
        with on_day(saturday), at_period("evening"):
            page = self.client.get(reverse("chores:routines") + "?period=morning")
        self.assertEqual(page.context["period"], "morning")
        self.assertEqual(page.context["now_period"], "evening")
        self.assertEqual([c["routine"] for c in page.context["cards"]], [weekend])
        with on_day(saturday + datetime.timedelta(days=1)):
            self.assertEqual(self.client.get(reverse("chores:routines") + "?period=morning").context["cards"], [])
            self.assertEqual(self.tick(weekend.steps.get()).status_code, 404)

    def test_htmx_tick_returns_card_with_celebration(self):
        routine = self.bedtime()
        steps = list(routine.steps.all())
        for step in steps[:3]:
            self.tick(step)
        response = self.tick(steps[3], htmx=True)
        self.assertTemplateUsed(response, "chores/_routine.html")
        self.assertContains(response, 'data-testid="routine-celebration"')
        self.assertContains(response, "animate-bounce")
        response = self.tick(steps[3], done=False, htmx=True)
        self.assertNotContains(response, 'data-testid="routine-celebration"')
        self.assertContains(response, "3 of 4 done")

    def test_no_celebration_when_turned_off(self):
        routine = self.bedtime(celebrate=False)
        for step in routine.steps.all():
            response = self.tick(step, htmx=True)
        self.assertContains(response, "All done!")
        self.assertNotContains(response, 'data-testid="routine-celebration"')

    def test_kid_ticks_own_steps_only(self):
        mine, avas = self.bedtime(), self.bedtime(member=self.ava)
        self.client.force_login(self.kid)
        self.assertEqual(self.tick(mine.steps.first()).status_code, 302)
        self.assertEqual(self.tick(avas.steps.first()).status_code, 403)
        self.assertFalse(RoutineStepCompletion.objects.filter(step__routine=avas).exists())
        with at_period("evening"):
            cards = {c["routine"].member.name: c for c in self.client.get(reverse("chores:routines")).context["cards"]}
        self.assertTrue(cards["Sam"]["can_tick"])
        self.assertFalse(cards["Ava"]["can_tick"])

    def test_kid_cannot_manage_routines(self):
        routine = self.bedtime()
        self.client.force_login(self.kid)
        for url in [reverse("chores:routine_manage"), reverse("chores:routine_create"),
                    reverse("chores:routine_update", args=[routine.pk]),
                    reverse("chores:routine_delete", args=[routine.pk])]:
            self.assertRedirects(self.client.get(url), reverse("school:my_agenda"), fetch_redirect_response=False)
        self.assertEqual(self.client.post(reverse("chores:routine_delete", args=[routine.pk])).status_code, 302)
        self.assertTrue(Routine.objects.filter(pk=routine.pk).exists())

    def test_other_family_cannot_tick(self):
        other = FamilyAccount.objects.create(name="Other", slug="other-r", owner=User.objects.create_user(username="r_other"))
        stranger_routine = Routine.objects.create(account=other, member=self.ava, title="X")
        stranger_step = RoutineStep.objects.create(routine=stranger_routine, title="Y")
        self.assertEqual(self.tick(stranger_step).status_code, 404)

    def test_free_plan_redirects_to_upgrade(self):
        step = self.bedtime().steps.first()
        FamilyAccount.objects.filter(pk=self.account.pk).update(tier=FamilyAccount.TIER_FREE)
        self.assertRedirects(self.tick(step), reverse("core:upgrade_required"), fetch_redirect_response=False)
        self.assertFalse(RoutineStepCompletion.objects.exists())

    def test_parent_creates_routine_with_steps(self):
        response = self.client.post(reverse("chores:routine_create"), {
            "title": "Bedtime", "emoji": "🌙", "member": self.sam.pk, "time_of_day": "evening",
            "steps": "🛁 Bath\n🪥 Brush teeth\n👕 Pajamas\n📖 Story", "celebrate": "on", "is_active": "on",
        })
        self.assertRedirects(response, reverse("chores:routine_manage"))
        routine = Routine.objects.get()
        self.assertEqual(routine.account, self.account)
        self.assertEqual(routine.weekdays, [])
        self.assertEqual([(s.emoji, s.title) for s in routine.steps.all()],
                         [("🛁", "Bath"), ("🪥", "Brush teeth"), ("👕", "Pajamas"), ("📖", "Story")])
        self.assertContains(self.client.get(reverse("chores:routine_manage")), "Sam · Bedtime · Every day ·")

    def test_edit_keeps_todays_ticks_for_unchanged_steps(self):
        routine = self.bedtime()
        bath, teeth = list(routine.steps.all())[:2]
        self.tick(bath)
        self.tick(teeth)
        form = RoutineForm(instance=routine, account=self.account, data={
            "title": "Bedtime", "member": self.sam.pk, "time_of_day": "evening", "is_active": "on",
            "steps": "📖 Story\nBath\nPajamas\nLights off",
        })
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        steps = list(routine.steps.all())
        self.assertEqual([s.title for s in steps], ["Story", "Bath", "Pajamas", "Lights off"])
        self.assertEqual(steps[0].emoji, "📖")
        self.assertIn(bath.pk, [s.pk for s in steps])
        self.assertEqual(list(RoutineStepCompletion.objects.values_list("step", flat=True)), [bath.pk])

    def test_form_needs_a_step_and_own_family_member(self):
        other = FamilyAccount.objects.create(name="Other", slug="other-f", owner=User.objects.create_user(username="f_other"))
        from core.models import FamilyMember
        outsider = FamilyMember.objects.create(account=other, name="Zed")
        form = RoutineForm(account=self.account, data={
            "title": "Morning", "member": outsider.pk, "time_of_day": "morning", "steps": "  \n ",
        })
        self.assertFalse(form.is_valid())
        self.assertIn("member", form.errors)
        self.assertIn("steps", form.errors)

    def test_delete_routine(self):
        routine = self.bedtime()
        self.tick(routine.steps.first())
        self.assertRedirects(self.client.post(reverse("chores:routine_delete", args=[routine.pk])),
                             reverse("chores:routine_manage"))
        self.assertFalse(RoutineStepCompletion.objects.exists())

    def test_empty_state_and_nav(self):
        page = self.client.get(reverse("chores:routines"))
        self.assertContains(page, 'data-testid="routines-empty"')
        self.assertContains(page, "+ Add Routine")
        self.assertContains(self.client.get(reverse("chores:chart")), 'data-testid="chores-routines-tab"')

    def test_export_includes_routines(self):
        from core.data_export import build_export_zip
        self.tick(self.bedtime().steps.first())
        names = zipfile.ZipFile(io.BytesIO(build_export_zip(self.account))).namelist()
        for name in ["routines.csv", "routine_steps.csv", "routine_step_completions.csv"]:
            self.assertIn(name, names)
