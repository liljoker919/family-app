"""#448 — kid logins vs. parents, per docs/KID_PERMISSIONS.md."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase
from django.urls import reverse

from core.models import FamilyAccount, FamilyMember, FamilyMembership
from core.permissions import can_manage, can_tick_for, is_kid, own_member, require_tick_for
from school.models import Student
from shopping.models import ShoppingItem, ShoppingList

User = get_user_model()


class KidFamilyMixin:
    def setUp(self):
        self.parent = User.objects.create_user(username="kp_parent", password="pass")
        self.account = FamilyAccount.objects.create(
            name="KP Family", slug="kp-family", owner=self.parent, tier=FamilyAccount.TIER_FAMILY,
            onboarding_complete=True,
        )
        FamilyMembership.objects.create(account=self.account, user=self.parent, role="owner")

        self.kid = User.objects.create_user(username="kp_kid", password="pass")
        self.kid_student = Student.objects.create(account=self.account, name="Sam")
        self.kid_student.member.user = self.kid
        self.kid_student.member.save(update_fields=["user"])
        FamilyMembership.objects.create(account=self.account, user=self.kid, role="student")
        self.kid_member = self.kid_student.member

        self.sibling_member = Student.objects.create(account=self.account, name="Ava").member
        self.parent_member = FamilyMember.objects.get(account=self.account, user=self.parent)

        other_owner = User.objects.create_user(username="kp_other", password="pass")
        other = FamilyAccount.objects.create(name="Other", slug="kp-other", owner=other_owner)
        self.other_family_member = FamilyMember.objects.create(account=other, name="Stranger")


class PermissionHelperTest(KidFamilyMixin, TestCase):
    def _request(self, user):
        request = RequestFactory().get("/")
        request.user = user
        membership = FamilyMembership.objects.get(user=user)
        request.account = membership.account
        request.membership_role = membership.role
        return request

    def test_kid_ticks_only_own_items(self):
        request = self._request(self.kid)
        self.assertTrue(is_kid(request))
        self.assertEqual(own_member(request), self.kid_member)
        self.assertTrue(can_tick_for(request, self.kid_member))
        self.assertFalse(can_tick_for(request, self.sibling_member))
        self.assertFalse(can_tick_for(request, self.parent_member))
        self.assertFalse(can_tick_for(request, None))  # whole-family items are parents' to tick
        self.assertFalse(can_tick_for(request, self.other_family_member))
        self.assertFalse(can_manage(request))
        with self.assertRaises(PermissionDenied):
            require_tick_for(request, self.sibling_member)

    def test_parent_ticks_anything_in_their_family_only(self):
        request = self._request(self.parent)
        self.assertFalse(is_kid(request))
        for member in (self.kid_member, self.sibling_member, self.parent_member, None):
            self.assertTrue(can_tick_for(request, member))
        self.assertFalse(can_tick_for(request, self.other_family_member))
        self.assertTrue(can_manage(request))
        require_tick_for(request, self.sibling_member)  # no exception

    def test_kid_without_member_row_ticks_nothing(self):
        self.kid_member.user = None
        self.kid_member.save(update_fields=["user"])
        request = self._request(self.kid)
        self.assertIsNone(own_member(request))
        self.assertFalse(can_tick_for(request, self.kid_member))


class KidListsAccessTest(KidFamilyMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.groceries = ShoppingList.default_for(self.account)
        self.packing = ShoppingList.objects.create(account=self.account, name="Packing", kind="checklist")
        self.towel = ShoppingItem.objects.create(account=self.account, shopping_list=self.packing, name="Towel")
        self.client.force_login(self.kid)

    def test_kid_sees_lists_in_menu_and_both_lists(self):
        page = self.client.get(reverse("shopping:list"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'href="/shopping/"')
        detail = self.client.get(reverse("shopping:list_detail", args=[self.packing.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "Towel")
        self.assertContains(detail, "Groceries")

    def test_kid_page_hides_parent_controls(self):
        detail = self.client.get(reverse("shopping:list_detail", args=[self.packing.pk]))
        for hidden in ("+ New List", 'data-testid="list-manage"', "Delete list", "Uncheck all",
                       reverse("shopping:item_update", args=[self.towel.pk]),
                       reverse("shopping:item_delete", args=[self.towel.pk])):
            self.assertNotContains(detail, hidden)
        self.assertContains(detail, "+ Add Item")

    def test_kid_adds_and_ticks_items(self):
        response = self.client.post(reverse("shopping:item_create"), {"shopping_list": self.packing.pk, "name": "Goggles"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(ShoppingItem.objects.filter(shopping_list=self.packing, name="Goggles").exists())

        self.client.post(reverse("shopping:item_toggle", args=[self.towel.pk]))
        self.towel.refresh_from_db()
        self.assertTrue(self.towel.checked)

    def test_kid_cannot_manage_lists_or_edit_delete_items(self):
        agenda = reverse("school:my_agenda")
        attempts = [
            ("get", reverse("shopping:list_create"), {}),
            ("post", reverse("shopping:list_create"), {"name": "Mine", "kind": "checklist", "color": "#64748B"}),
            ("post", reverse("shopping:list_update", args=[self.packing.pk]), {"name": "Renamed", "kind": "checklist", "color": "#64748B"}),
            ("post", reverse("shopping:list_delete", args=[self.packing.pk]), {}),
            ("post", reverse("shopping:list_move", args=[self.packing.pk, "left"]), {}),
            ("post", reverse("shopping:list_reset", args=[self.packing.pk]), {"action": "remove_checked"}),
            ("post", reverse("shopping:item_update", args=[self.towel.pk]), {"shopping_list": self.packing.pk, "name": "Hacked"}),
            ("post", reverse("shopping:item_delete", args=[self.towel.pk]), {}),
            ("post", reverse("shopping:quick_add"), {"name": "Candy"}),
        ]
        for method, url, data in attempts:
            with self.subTest(url=url, method=method):
                response = getattr(self.client, method)(url, data)
                self.assertRedirects(response, agenda, fetch_redirect_response=False)

        self.assertTrue(ShoppingList.objects.filter(pk=self.packing.pk, name="Packing").exists())
        self.assertFalse(ShoppingList.objects.filter(name="Mine").exists())
        self.assertTrue(ShoppingItem.objects.filter(pk=self.towel.pk, name="Towel").exists())
        self.assertFalse(ShoppingItem.objects.filter(name="Candy").exists())

    def test_kid_still_kept_out_of_parent_modules(self):
        for url in ["/dashboard/", "/tasks/", "/vehicles/", "/cookbook/", "/family/", "/profile/", "/help/", "/ops/"]:
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), reverse("school:my_agenda"), fetch_redirect_response=False)

    def test_kid_reaches_manifest_service_worker_and_offline_page(self):
        """#506 — the browser/OS fetches these on a kid's device too (install
        prompt, SW registration); StudentAccessMiddleware must never bounce
        them to My Agenda like it does the parent-only pages above."""
        for url in ["/manifest.webmanifest", "/sw.js", "/offline/"]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_parent_still_sees_every_control(self):
        self.client.force_login(self.parent)
        detail = self.client.get(reverse("shopping:list_detail", args=[self.packing.pk]))
        self.assertContains(detail, 'data-testid="list-manage"')
        self.assertContains(detail, reverse("shopping:item_delete", args=[self.towel.pk]))


class KidAnalyticsTest(TestCase):
    """Children's privacy policy: no analytics while a kid login is signed in."""

    def _ctx(self, role):
        from django.test import RequestFactory, override_settings  # noqa: PLC0415

        from core.context_processors import umami  # noqa: PLC0415

        request = RequestFactory().get("/")
        request.membership_role = role
        with override_settings(UMAMI_WEBSITE_ID="site-123"):
            return umami(request)

    def test_umami_off_for_kids_on_for_everyone_else(self):
        self.assertEqual(self._ctx("student"), {"UMAMI_WEBSITE_ID": ""})
        self.assertEqual(self._ctx("owner"), {"UMAMI_WEBSITE_ID": "site-123"})
        self.assertEqual(self._ctx(None), {"UMAMI_WEBSITE_ID": "site-123"})


class PrivacyPolicyChildrenTest(TestCase):
    def test_children_section_and_retention_are_published(self):
        from django.urls import reverse  # noqa: PLC0415

        page = self.client.get(reverse("core:privacy_policy"))
        self.assertContains(page, 'id="children"')
        self.assertContains(page, "We record who agreed, when, and to which version of this policy")
        self.assertContains(page, "We don't run any analytics while a child is signed in")
        self.assertContains(page, "from our backups within 30 days")
        self.assertContains(page, "whatever the child's age")
