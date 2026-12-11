"""#430 — stars & rewards."""

from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from .models import ChoreCompletion, Redemption, Reward, StarEntry
from .tests import ChoreFamilyMixin


class StarFamilyMixin(ChoreFamilyMixin):
    def setUp(self):
        super().setUp()
        self.movie = Reward.objects.create(account=self.account, title="Pick the movie", emoji="🍿", cost=3)

    def balance(self, member):
        return StarEntry.balance(member)

    def ask(self, reward, member):
        return self.client.post(reverse("chores:request_reward", args=[reward.pk]), {"member": member.pk})


class EarningStarsTest(StarFamilyMixin, TestCase):
    def test_two_star_chore_adds_two_and_untick_takes_them_back(self):
        """#430 acceptance: completing a 2-star chore increases balance by 2."""
        chore = self.chore("Dishes", self.sam, stars=2)
        self.tick(chore, self.sam)
        self.assertEqual(self.balance(self.sam), 2)
        entry = StarEntry.objects.get(member=self.sam)
        self.assertEqual((entry.kind, entry.note), ("chore", "Dishes"))

        self.tick(chore, self.sam)  # double tap doesn't double count
        self.assertEqual(self.balance(self.sam), 2)

        self.tick(chore, self.sam, done=False)
        self.assertEqual(self.balance(self.sam), 0)
        self.assertFalse(StarEntry.objects.exists())

    def test_zero_star_chore_and_changed_value_keeps_history(self):
        chore = self.chore("Make bed", self.sam, stars=0)
        self.tick(chore, self.sam)
        self.assertEqual(self.balance(self.sam), 0)
        paid = self.chore("Walk dog", self.sam, stars=1)
        self.tick(paid, self.sam)
        paid.stars = 5
        paid.save()
        self.assertEqual(self.balance(self.sam), 1)

    def test_chart_shows_star_values_and_balances(self):
        chore = self.chore("Dishes", self.sam, stars=2)
        self.tick(chore, self.sam)
        page = self.client.get(reverse("chores:chart"))
        self.assertContains(page, "+2 ⭐")
        self.assertContains(page, 'data-testid="column-stars">⭐ 2')

    def test_chore_form_sets_stars(self):
        self.client.post(reverse("chores:chore_create"), {
            "title": "Laundry", "stars": 4, "assignees": [self.ava.pk], "repeat": "daily",
            "start_date": "2026-12-01", "is_active": "on",
        })
        chore = __import__("chores.models", fromlist=["Chore"]).Chore.objects.get(title="Laundry")
        self.assertEqual(chore.stars, 4)


class RedeemingTest(StarFamilyMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.chores = self.chore("Dishes", self.sam, stars=2)
        self.tick(self.chores, self.sam)
        self.client.post(reverse("chores:adjust_stars", args=[self.sam.pk]), {"amount": 3, "note": "Helped grandma"})
        self.assertEqual(self.balance(self.sam), 5)

    def test_kid_asks_parent_approves_then_stars_are_spent(self):
        """#430 acceptance: stars only leave after a parent approves; redeeming deducts and logs it."""
        self.client.force_login(self.kid)
        self.ask(self.movie, self.sam)
        redemption = Redemption.objects.get()
        self.assertEqual(redemption.status, "pending")
        self.assertEqual(self.balance(self.sam), 5)  # not spent yet

        page = self.client.get(reverse("chores:stars"))
        self.assertContains(page, "wants <strong>Pick the movie</strong>")
        self.assertNotContains(page, "Approve")
        # A kid can't approve their own request.
        response = self.client.post(reverse("chores:decide_redemption", args=[redemption.pk]), {"decision": "approve"})
        self.assertRedirects(response, reverse("school:my_agenda"), fetch_redirect_response=False)
        self.assertEqual(Redemption.objects.get().status, "pending")

        self.client.force_login(self.parent)
        self.client.post(reverse("chores:decide_redemption", args=[redemption.pk]), {"decision": "approve"})
        redemption.refresh_from_db()
        self.assertEqual(redemption.status, "approved")
        self.assertEqual(redemption.decided_by, self.parent)
        self.assertEqual(self.balance(self.sam), 2)
        spent = StarEntry.objects.get(kind="reward")
        self.assertEqual((spent.amount, spent.note, spent.redemption), (-3, "Pick the movie", redemption))

    def test_denied_request_spends_nothing(self):
        self.client.force_login(self.kid)
        self.ask(self.movie, self.sam)
        self.client.force_login(self.parent)
        self.client.post(reverse("chores:decide_redemption", args=[Redemption.objects.get().pk]), {"decision": "deny"})
        self.assertEqual(Redemption.objects.get().status, "denied")
        self.assertEqual(self.balance(self.sam), 5)

    def test_pending_stars_are_reserved_and_not_enough_is_refused(self):
        self.client.force_login(self.kid)
        self.ask(self.movie, self.sam)  # 3 of 5
        self.ask(self.movie, self.sam)  # only 2 free
        self.assertEqual(Redemption.objects.count(), 1)
        big = Reward.objects.create(account=self.account, title="Theme park", cost=100)
        self.ask(big, self.sam)
        self.assertEqual(Redemption.objects.count(), 1)

    def test_kid_cannot_spend_siblings_stars(self):
        StarEntry.objects.create(account=self.account, member=self.ava, amount=10, kind="adjust")
        self.client.force_login(self.kid)
        self.assertEqual(self.ask(self.movie, self.ava).status_code, 403)
        self.assertFalse(Redemption.objects.exists())

    def test_parent_giving_a_reward_approves_it_at_once(self):
        self.ask(self.movie, self.sam)
        self.assertEqual(Redemption.objects.get().status, "approved")
        self.assertEqual(self.balance(self.sam), 2)

    def test_approval_checks_balance_again(self):
        self.client.force_login(self.kid)
        self.ask(self.movie, self.sam)
        self.client.force_login(self.parent)
        self.client.post(reverse("chores:adjust_stars", args=[self.sam.pk]), {"amount": -4})
        self.client.post(reverse("chores:decide_redemption", args=[Redemption.objects.get().pk]), {"decision": "approve"})
        self.assertEqual(Redemption.objects.get().status, "pending")
        self.assertEqual(self.balance(self.sam), 1)

    def test_answered_request_cannot_be_answered_again(self):
        self.ask(self.movie, self.sam)
        redemption = Redemption.objects.get()
        self.client.post(reverse("chores:decide_redemption", args=[redemption.pk]), {"decision": "approve"})
        self.assertEqual(self.balance(self.sam), 2)


class ParentToolsTest(StarFamilyMixin, TestCase):
    def test_adjust_requires_parent_and_a_number(self):
        self.client.post(reverse("chores:adjust_stars", args=[self.ava.pk]), {"amount": "abc"})
        self.client.post(reverse("chores:adjust_stars", args=[self.ava.pk]), {"amount": "0"})
        self.assertFalse(StarEntry.objects.exists())
        self.client.post(reverse("chores:adjust_stars", args=[self.ava.pk]), {"amount": "-2", "note": "Fighting"})
        self.assertEqual(self.balance(self.ava), -2)
        self.client.force_login(self.kid)
        response = self.client.post(reverse("chores:adjust_stars", args=[self.sam.pk]), {"amount": 99})
        self.assertRedirects(response, reverse("school:my_agenda"), fetch_redirect_response=False)
        self.assertEqual(self.balance(self.sam), 0)

    def test_allowance_owed_and_pay_out(self):
        StarEntry.objects.create(account=self.account, member=self.sam, amount=10, kind="adjust")
        self.client.post(reverse("chores:allowance_settings"), {"allowance_per_star": "$0.25"})
        self.account.refresh_from_db()
        self.assertEqual(self.account.allowance_per_star, Decimal("0.25"))
        page = self.client.get(reverse("chores:stars"))
        self.assertContains(page, "$2.50 in allowance")

        self.client.post(reverse("chores:pay_out", args=[self.sam.pk]))
        self.assertEqual(self.balance(self.sam), 0)
        payout = StarEntry.objects.get(kind="payout")
        self.assertEqual((payout.amount, payout.note), (-10, "$2.50 paid"))

        self.client.post(reverse("chores:allowance_settings"), {"allowance_per_star": "lots"})
        self.account.refresh_from_db()
        self.assertEqual(self.account.allowance_per_star, Decimal("0.25"))
        self.client.post(reverse("chores:allowance_settings"), {"allowance_per_star": ""})
        self.account.refresh_from_db()
        self.assertIsNone(self.account.allowance_per_star)

    def test_rewards_crud_and_kids_cannot_manage(self):
        self.client.post(reverse("chores:reward_create"), {"title": "Ice cream", "emoji": "🍦", "cost": 5, "is_active": "on"})
        reward = Reward.objects.get(title="Ice cream")
        self.client.post(reverse("chores:reward_update", args=[reward.pk]), {"title": "Big ice cream", "cost": 8, "is_active": "on"})
        reward.refresh_from_db()
        self.assertEqual((reward.title, reward.cost), ("Big ice cream", 8))
        bad = self.client.post(reverse("chores:reward_create"), {"title": "Free", "cost": 0, "is_active": "on"})
        self.assertContains(bad, "at least 1 star")

        self.client.force_login(self.kid)
        for url in [reverse("chores:reward_create"), reverse("chores:reward_update", args=[reward.pk]),
                    reverse("chores:reward_delete", args=[reward.pk]), reverse("chores:allowance_settings"),
                    reverse("chores:pay_out", args=[self.sam.pk])]:
            with self.subTest(url=url):
                self.assertRedirects(self.client.post(url, {}), reverse("school:my_agenda"), fetch_redirect_response=False)

        self.client.force_login(self.parent)
        self.client.post(reverse("chores:reward_delete", args=[reward.pk]))
        self.assertFalse(Reward.objects.filter(pk=reward.pk).exists())

    def test_kid_sees_everyones_balance_but_only_own_ledger(self):
        StarEntry.objects.create(account=self.account, member=self.sam, amount=4, kind="adjust", note="Sam bonus")
        StarEntry.objects.create(account=self.account, member=self.ava, amount=7, kind="adjust", note="Ava bonus")
        self.client.force_login(self.kid)
        page = self.client.get(reverse("chores:stars"))
        self.assertContains(page, 'data-member="Ava"')
        self.assertContains(page, "⭐ 7")
        self.assertContains(page, "Sam bonus")
        self.assertNotContains(page, "Ava bonus")
        self.assertNotContains(page, "Add or take away stars")
        self.assertContains(page, "Ask for it")

    def test_other_family_cannot_reach_rewards(self):
        from core.models import FamilyAccount, FamilyMembership  # noqa: PLC0415

        stranger = __import__("django.contrib.auth", fromlist=["get_user_model"]).get_user_model().objects.create_user(
            username="st_stranger", password="pass")
        other = FamilyAccount.objects.create(name="Other", slug="st-other", owner=stranger, tier="family",
                                             onboarding_complete=True)
        FamilyMembership.objects.create(account=other, user=stranger, role="owner")
        self.client.force_login(stranger)
        self.assertEqual(self.ask(self.movie, self.sam).status_code, 404)
        self.assertEqual(self.client.post(reverse("chores:adjust_stars", args=[self.sam.pk]), {"amount": 5}).status_code, 404)
        self.assertFalse(StarEntry.objects.exists())

    def test_deleting_a_completion_cascades_its_stars(self):
        chore = self.chore("Dishes", self.sam, stars=3)
        self.tick(chore, self.sam)
        ChoreCompletion.objects.all().delete()
        self.assertEqual(self.balance(self.sam), 0)
