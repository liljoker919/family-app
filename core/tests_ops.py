"""#385 — staff-only ops dashboard."""

import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from core.models import FamilyAccount, FamilyMembership
from core.ops import build_ops_context

User = get_user_model()


def _family(name, **fields):
    owner = User.objects.create_user(username=f"{name.lower()}_owner", password="pass")
    account = FamilyAccount.objects.create(name=name, slug=name.lower(), owner=owner, **fields)
    FamilyMembership.objects.create(account=account, user=owner, role="owner")
    return account


class OpsNumbersTest(TestCase):
    def setUp(self):
        _family("Paid1", tier="family", onboarding_complete=True)
        _family("Paid2", tier="family")
        _family("Beta", comped=True, comp_note="beta feedback family")
        _family("Free1")
        _family("Free2")
        _family("Gone", is_active=False)  # canceled Family, back on Free

    def test_breakdown_mrr_and_churn(self):
        ctx = build_ops_context()
        c = ctx["counts"]
        self.assertEqual((c["total"], c["paying"], c["comped"], c["free"], c["churned"]), (6, 2, 1, 2, 1))
        self.assertEqual(ctx["mrr"], Decimal("9.98"))  # comped never counts as revenue
        self.assertEqual(ctx["churn_rate"], 33)  # 1 of the 3 that ever paid
        self.assertEqual(ctx["paid_share"], 33)
        self.assertEqual([a.name for a in ctx["comped_accounts"]], ["Beta"])

    def test_paying_account_that_is_also_comped_counts_once_as_paying(self):
        FamilyAccount.objects.filter(name="Beta").update(tier="family")
        c = build_ops_context()["counts"]
        self.assertEqual((c["paying"], c["comped"]), (3, 0))

    def test_signups_by_week(self):
        now = timezone.now()
        old = _family("Old")
        FamilyAccount.objects.filter(pk=old.pk).update(created_at=now - datetime.timedelta(weeks=3))
        ancient = _family("Ancient")
        FamilyAccount.objects.filter(pk=ancient.pk).update(created_at=now - datetime.timedelta(weeks=20))

        ctx = build_ops_context(now=now)
        weeks = ctx["signup_weeks"]
        self.assertEqual(len(weeks), 8)
        self.assertEqual(weeks[0]["count"], 6)  # this week: the setUp families
        self.assertEqual(weeks[3]["count"], 1)  # three weeks ago
        self.assertEqual(sum(w["count"] for w in weeks), 7)  # 20 weeks ago is outside the table
        self.assertEqual(weeks[0]["bar"], 100)
        self.assertEqual(ctx["signups_this_week"], 6)

    def test_people_signed_in_last_7_days(self):
        User.objects.filter(username="paid1_owner").update(last_login=timezone.now())
        User.objects.filter(username="free1_owner").update(last_login=timezone.now() - datetime.timedelta(days=30))
        users = build_ops_context()["users"]
        self.assertEqual(users["active_7d"], 1)
        self.assertEqual(users["total"], 6)

    def test_empty_database(self):
        FamilyAccount.objects.all().delete()
        ctx = build_ops_context()
        self.assertEqual(ctx["counts"]["total"], 0)
        self.assertEqual(ctx["mrr"], Decimal("0"))
        self.assertIsNone(ctx["churn_rate"])
        self.assertIsNone(ctx["paid_share"])


class OpsAccessTest(TestCase):
    def setUp(self):
        self.member = _family("Regular", tier="family", onboarding_complete=True).owner
        self.staff = _family("Staffers", onboarding_complete=True).owner
        self.staff.is_staff = True
        self.staff.save()

    def test_signed_out_goes_to_login(self):
        response = self.client.get("/ops/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_non_staff_gets_403_and_no_sidebar_link(self):
        self.client.force_login(self.member)
        self.assertEqual(self.client.get("/ops/").status_code, 403)
        self.assertNotContains(self.client.get("/dashboard/"), 'data-testid="sidebar-ops"')

    def test_staff_sees_dashboard_and_sidebar_link(self):
        self.client.force_login(self.staff)
        response = self.client.get("/ops/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-testid="ops-dashboard"')
        self.assertContains(response, 'data-testid="sidebar-ops"')
        self.assertContains(response, "Estimated MRR")
        self.assertContains(response, "$4.99")  # one paying family
        self.assertContains(response, "Regular")  # newest families table

    def test_staff_on_free_plan_still_reaches_it(self):
        """Not a paid feature: staff on a Free family aren't sent to /upgrade/."""
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get("/ops/").status_code, 200)
