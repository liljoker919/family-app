from django.contrib.auth import get_user_model
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse

from cookbook.models import Ingredient, Recipe
from shopping.models import ShoppingItem, _guess_category

User = get_user_model()


class GuessCategoryTest(TestCase):
    # ── Produce ───────────────────────────────────────────────────────────────

    def test_spinach_is_produce(self):
        self.assertEqual(_guess_category("spinach"), "PRODUCE")

    def test_tomato_is_produce(self):
        self.assertEqual(_guess_category("Roma tomato"), "PRODUCE")

    def test_garlic_is_produce(self):
        self.assertEqual(_guess_category("garlic cloves"), "PRODUCE")

    # ── Meat ─────────────────────────────────────────────────────────────────

    def test_chicken_is_meat(self):
        self.assertEqual(_guess_category("chicken breast"), "MEAT")

    def test_ground_beef_is_meat(self):
        self.assertEqual(_guess_category("ground beef"), "MEAT")

    def test_bacon_is_meat(self):
        self.assertEqual(_guess_category("bacon strips"), "MEAT")

    # ── Dairy ────────────────────────────────────────────────────────────────

    def test_butter_is_dairy(self):
        self.assertEqual(_guess_category("butter"), "DAIRY")

    def test_cheese_is_dairy(self):
        self.assertEqual(_guess_category("cheddar cheese"), "DAIRY")

    def test_milk_is_dairy(self):
        self.assertEqual(_guess_category("whole milk"), "DAIRY")

    # ── Fallback ─────────────────────────────────────────────────────────────

    def test_unknown_ingredient_defaults_to_pantry(self):
        self.assertEqual(_guess_category("quinoa"), "PANTRY")

    def test_soy_sauce_defaults_to_pantry(self):
        self.assertEqual(_guess_category("soy sauce"), "PANTRY")

    def test_case_insensitive_matching(self):
        self.assertEqual(_guess_category("SPINACH"), "PRODUCE")
        self.assertEqual(_guess_category("Chicken Breast"), "MEAT")


class AddRecipeIngredientsTest(TestCase):
    def setUp(self):
        from core.models import FamilyAccount, FamilyMembership  # noqa: PLC0415

        self.user = User.objects.create_user(username="testuser", password="testpass")
        self.account = FamilyAccount.objects.create(
            name="Test Family", slug="test-family-1", owner=self.user, tier=FamilyAccount.TIER_FAMILY,
        )
        FamilyMembership.objects.create(account=self.account, user=self.user, role="owner")
        self.client = Client()
        self.client.login(username="testuser", password="testpass")
        self.recipe = Recipe.objects.create(account=self.account, title="Test Recipe", category="DINNER")
        Ingredient.objects.create(recipe=self.recipe, name="Chicken", quantity=2, unit="POUND")
        Ingredient.objects.create(recipe=self.recipe, name="Garlic", quantity=3, unit="PIECE")

    def _post(self, recipe_pk=None):
        pk = recipe_pk or self.recipe.pk
        return self.client.post(reverse("shopping:add_recipe", kwargs={"recipe_pk": pk}))

    def test_imports_all_ingredients(self):
        self._post()
        self.assertEqual(ShoppingItem.objects.count(), 2)

    def test_sets_source_recipe_fk(self):
        self._post()
        self.assertTrue(
            ShoppingItem.objects.filter(name="Chicken", source_recipe=self.recipe).exists()
        )

    def test_category_auto_detected(self):
        self._post()
        self.assertEqual(ShoppingItem.objects.get(name="Chicken").category, "MEAT")
        self.assertEqual(ShoppingItem.objects.get(name="Garlic").category, "PRODUCE")

    def test_skips_existing_name_case_insensitive(self):
        ShoppingItem.objects.create(account=self.account, name="chicken", category="MEAT")
        self._post()
        # "Chicken" already on list (case-insensitive) — only Garlic added
        self.assertEqual(ShoppingItem.objects.count(), 2)

    def test_redirects_to_recipe_detail(self):
        response = self._post()
        self.assertRedirects(
            response,
            reverse("cookbook:recipe_detail", kwargs={"pk": self.recipe.pk}),
        )

    def test_empty_recipe_creates_no_items(self):
        empty = Recipe.objects.create(account=self.account, title="Empty", category="LUNCH")
        self._post(recipe_pk=empty.pk)
        self.assertEqual(ShoppingItem.objects.count(), 0)

    def test_unauthenticated_redirects_to_login(self):
        self.client.logout()
        response = self._post()
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])


class ShoppingListViewTest(TestCase):
    def setUp(self):
        from core.models import FamilyAccount, FamilyMembership  # noqa: PLC0415

        self.user = User.objects.create_user(username="shopper", password="pass")
        self.account = FamilyAccount.objects.create(name="Shopper Family", slug="shopper-family", owner=self.user)
        FamilyMembership.objects.create(account=self.account, user=self.user, role="owner")
        self.client = Client()
        self.client.login(username="shopper", password="pass")
        ShoppingItem.objects.create(account=self.account, name="Apples", category="PRODUCE")
        ShoppingItem.objects.create(account=self.account, name="Sourdough", category="BAKERY")

    def test_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("shopping:list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_returns_200_and_lists_items(self):
        response = self.client.get(reverse("shopping:list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Apples")
        self.assertContains(response, "Sourdough")


class ShoppingItemCRUDTest(TestCase):
    def setUp(self):
        from core.models import FamilyAccount, FamilyMembership  # noqa: PLC0415

        self.user = User.objects.create_user(username="shopper2", password="pass")
        self.account = FamilyAccount.objects.create(name="Shopper2 Family", slug="shopper2-family", owner=self.user)
        FamilyMembership.objects.create(account=self.account, user=self.user, role="owner")
        self.client = Client()
        self.client.login(username="shopper2", password="pass")
        self.item = ShoppingItem.objects.create(account=self.account, name="Milk", category="DAIRY")

    def test_create_adds_item_and_redirects_to_list(self):
        response = self.client.post(
            reverse("shopping:item_create"),
            {"name": "Eggs", "category": "DAIRY"},
        )
        self.assertRedirects(response, reverse("shopping:list_detail", args=[self.item.shopping_list_id]))
        self.assertTrue(ShoppingItem.objects.filter(name="Eggs").exists())

    def test_create_requires_login(self):
        self.client.logout()
        response = self.client.post(
            reverse("shopping:item_create"),
            {"name": "Test Item", "category": "PANTRY"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_update_changes_name_and_redirects_to_list(self):
        response = self.client.post(
            reverse("shopping:item_update", kwargs={"pk": self.item.pk}),
            {"name": "Whole Milk", "category": "DAIRY"},
        )
        self.assertRedirects(response, reverse("shopping:list_detail", args=[self.item.shopping_list_id]))
        self.item.refresh_from_db()
        self.assertEqual(self.item.name, "Whole Milk")

    def test_delete_removes_item_and_redirects_to_list(self):
        response = self.client.post(
            reverse("shopping:item_delete", kwargs={"pk": self.item.pk}),
        )
        self.assertRedirects(response, reverse("shopping:list_detail", args=[self.item.shopping_list_id]))
        self.assertFalse(ShoppingItem.objects.filter(pk=self.item.pk).exists())


class QuickAddItemTest(TestCase):
    def setUp(self):
        from core.models import FamilyAccount, FamilyMembership  # noqa: PLC0415

        self.user = User.objects.create_user(username="quickadder", password="pass")
        self.account = FamilyAccount.objects.create(name="Quick Family", slug="quick-family", owner=self.user)
        FamilyMembership.objects.create(account=self.account, user=self.user, role="owner")
        self.client = Client()
        self.client.login(username="quickadder", password="pass")

    def test_htmx_request_creates_item_and_returns_partial(self):
        response = self.client.post(
            reverse("shopping:quick_add"),
            {"name": "Bananas"},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "core/_shopping_items.html")
        self.assertTrue(ShoppingItem.objects.filter(account=self.account, name="Bananas").exists())
        self.assertContains(response, "Bananas")

    def test_category_is_guessed(self):
        self.client.post(reverse("shopping:quick_add"), {"name": "chicken breast"}, HTTP_HX_REQUEST="true")
        self.assertEqual(ShoppingItem.objects.get(name="chicken breast").category, "MEAT")

    def test_blank_name_creates_no_item(self):
        self.client.post(reverse("shopping:quick_add"), {"name": "  "}, HTTP_HX_REQUEST="true")
        self.assertEqual(ShoppingItem.objects.count(), 0)

    def test_non_htmx_request_redirects_to_dashboard(self):
        response = self.client.post(reverse("shopping:quick_add"), {"name": "Bread"})
        self.assertRedirects(response, reverse("core:dashboard"))
        self.assertTrue(ShoppingItem.objects.filter(name="Bread").exists())

    def test_unauthenticated_redirects_to_login(self):
        self.client.logout()
        response = self.client.post(reverse("shopping:quick_add"), {"name": "Bread"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])


def _shop_family(username):
    from core.models import FamilyAccount, FamilyMembership  # noqa: PLC0415

    user = User.objects.create_user(username=username, password="pass")
    account = FamilyAccount.objects.create(name=f"{username} fam", slug=f"{username}-fam", owner=user)
    FamilyMembership.objects.create(account=account, user=user, role="owner")
    return user, account


class MultipleListsTest(TestCase):
    """#431 — named lists: Groceries by default, plus custom checklists."""

    def setUp(self):
        from shopping.models import ShoppingList  # noqa: PLC0415

        self.ShoppingList = ShoppingList
        self.user, self.account = _shop_family("lister")
        self.client.login(username="lister", password="pass")
        self.groceries = ShoppingList.default_for(self.account)

    def test_default_list_is_groceries_and_created_once(self):
        self.assertEqual(self.groceries.name, "Groceries")
        self.assertTrue(self.groceries.is_grocery)
        self.assertEqual(self.ShoppingList.default_for(self.account), self.groceries)
        self.assertEqual(self.ShoppingList.objects.filter(account=self.account).count(), 1)

    def test_items_without_a_list_land_on_groceries(self):
        item = ShoppingItem.objects.create(account=self.account, name="Milk")
        self.assertEqual(item.shopping_list, self.groceries)

    def test_create_beach_packing_checklist(self):
        response = self.client.post(reverse("shopping:list_create"), {
            "name": "Beach trip packing", "kind": "checklist", "emoji": "🏖️", "color": "#0EA5E9",
        })
        packing = self.ShoppingList.objects.get(name="Beach trip packing")
        self.assertRedirects(response, reverse("shopping:list_detail", args=[packing.pk]), fetch_redirect_response=False)
        self.assertEqual(packing.account, self.account)
        self.assertFalse(packing.is_grocery)
        self.assertGreater(packing.sort_order, self.groceries.sort_order)

        self.client.post(reverse("shopping:item_create"), {"shopping_list": packing.pk, "name": "Sunscreen"})
        self.assertEqual(ShoppingItem.objects.get(name="Sunscreen").shopping_list, packing)

        page = self.client.get(reverse("shopping:list_detail", args=[packing.pk]))
        self.assertContains(page, "Sunscreen")
        self.assertContains(page, 'data-testid="checklist"')
        self.assertContains(page, "Beach trip packing")
        self.assertContains(page, "Groceries")  # tab

    def test_lists_are_separate(self):
        packing = self.ShoppingList.objects.create(account=self.account, name="Packing", kind="checklist")
        ShoppingItem.objects.create(account=self.account, name="Towels", shopping_list=packing)
        ShoppingItem.objects.create(account=self.account, name="Bread")
        groceries_page = self.client.get(reverse("shopping:list"))
        self.assertContains(groceries_page, "Bread")
        self.assertNotContains(groceries_page, "Towels")
        packing_page = self.client.get(reverse("shopping:list_detail", args=[packing.pk]))
        self.assertContains(packing_page, "Towels")
        self.assertNotContains(packing_page, "Bread")

    def test_rename_and_delete_list(self):
        costco = self.ShoppingList.objects.create(account=self.account, name="Costco")
        ShoppingItem.objects.create(account=self.account, name="Paper towels", shopping_list=costco)
        self.client.post(reverse("shopping:list_update", args=[costco.pk]), {"name": "Costco run", "kind": "grocery", "color": "#64748B"})
        costco.refresh_from_db()
        self.assertEqual(costco.name, "Costco run")
        response = self.client.post(reverse("shopping:list_delete", args=[costco.pk]))
        self.assertRedirects(response, reverse("shopping:list"), fetch_redirect_response=False)
        self.assertFalse(self.ShoppingList.objects.filter(pk=costco.pk).exists())
        self.assertFalse(ShoppingItem.objects.filter(name="Paper towels").exists())

    def test_deleting_groceries_recreates_it_lazily(self):
        self.client.post(reverse("shopping:list_delete", args=[self.groceries.pk]))
        self.assertEqual(self.client.get(reverse("shopping:list")).status_code, 200)
        self.assertTrue(self.ShoppingList.objects.filter(account=self.account, name="Groceries").exists())

    def test_reorder_lists(self):
        packing = self.ShoppingList.objects.create(account=self.account, name="Packing", kind="checklist")
        self.client.post(reverse("shopping:list_move", args=[packing.pk, "left"]))
        self.assertEqual(list(self.ShoppingList.objects.filter(account=self.account)), [packing, self.groceries])
        self.client.post(reverse("shopping:list_move", args=[packing.pk, "right"]))
        self.assertEqual(list(self.ShoppingList.objects.filter(account=self.account)), [self.groceries, packing])
        self.assertEqual(self.client.post(reverse("shopping:list_move", args=[packing.pk, "sideways"])).status_code, 404)

    def test_checklist_toggle_uncheck_all_and_remove_checked(self):
        packing = self.ShoppingList.objects.create(account=self.account, name="Packing", kind="checklist")
        hat = ShoppingItem.objects.create(account=self.account, name="Hat", shopping_list=packing)
        towel = ShoppingItem.objects.create(account=self.account, name="Towel", shopping_list=packing)

        response = self.client.post(reverse("shopping:item_toggle", args=[hat.pk]), HTTP_HX_REQUEST="true")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-checked="true"')
        hat.refresh_from_db()
        self.assertTrue(hat.checked)

        self.client.post(reverse("shopping:list_reset", args=[packing.pk]), {"action": "uncheck"})
        hat.refresh_from_db()
        self.assertFalse(hat.checked)

        self.client.post(reverse("shopping:item_toggle", args=[towel.pk]))
        self.client.post(reverse("shopping:list_reset", args=[packing.pk]), {"action": "remove_checked"})
        self.assertEqual(list(packing.items.values_list("name", flat=True)), ["Hat"])

    def test_other_familys_lists_are_off_limits(self):
        _, other = _shop_family("snoop")
        theirs = self.ShoppingList.objects.create(account=other, name="Secret")
        item = ShoppingItem.objects.create(account=other, name="Gift", shopping_list=theirs)
        self.assertEqual(self.client.get(reverse("shopping:list_detail", args=[theirs.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("shopping:list_delete", args=[theirs.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("shopping:item_toggle", args=[item.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("shopping:list_reset", args=[theirs.pk]), {"action": "remove_checked"}).status_code, 404)
        # Can't add into it, either.
        response = self.client.post(reverse("shopping:item_create"), {"shopping_list": theirs.pk, "name": "Sneaky"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ShoppingItem.objects.filter(name="Sneaky").exists())
        self.assertEqual(self.client.post(reverse("shopping:quick_add"), {"name": "Sneaky", "list": theirs.pk}).status_code, 404)

    def test_quick_add_targets_picked_list(self):
        packing = self.ShoppingList.objects.create(account=self.account, name="Packing", kind="checklist")
        response = self.client.post(reverse("shopping:quick_add"), {"name": "Goggles", "list": packing.pk}, HTTP_HX_REQUEST="true")
        self.assertEqual(ShoppingItem.objects.get(name="Goggles").shopping_list, packing)
        self.assertContains(response, "Goggles")  # widget re-renders the picked list
        self.client.post(reverse("shopping:quick_add"), {"name": "Apples"})
        self.assertEqual(ShoppingItem.objects.get(name="Apples").shopping_list, self.groceries)

    def test_dashboard_widget_switches_list(self):
        packing = self.ShoppingList.objects.create(account=self.account, name="Packing", kind="checklist")
        ShoppingItem.objects.create(account=self.account, name="Flippers", shopping_list=packing)
        response = self.client.get(reverse("shopping:widget"), {"list": packing.pk})
        self.assertContains(response, "Flippers")
        dashboard = self.client.get("/dashboard/")
        self.assertContains(dashboard, 'name="list"')  # picker shows with 2+ lists
        self.assertNotContains(dashboard, "Flippers")  # default widget shows Groceries


class RecipeToListTest(TestCase):
    def setUp(self):
        from cookbook.models import Ingredient, Recipe  # noqa: PLC0415
        from core.models import FamilyAccount  # noqa: PLC0415
        from shopping.models import ShoppingList  # noqa: PLC0415

        self.user, self.account = _shop_family("chef431")
        self.account.tier = FamilyAccount.TIER_FAMILY
        self.account.save(update_fields=["tier"])
        self.client.login(username="chef431", password="pass")
        self.recipe = Recipe.objects.create(account=self.account, title="Tacos")
        Ingredient.objects.create(recipe=self.recipe, name="Tortillas")
        Ingredient.objects.create(recipe=self.recipe, name="Cheddar")
        self.groceries = ShoppingList.default_for(self.account)
        self.costco = ShoppingList.objects.create(account=self.account, name="Costco")

    def test_default_target_is_groceries(self):
        self.client.post(reverse("shopping:add_recipe", args=[self.recipe.pk]))
        self.assertEqual(set(self.groceries.items.values_list("name", flat=True)), {"Tortillas", "Cheddar"})

    def test_picked_list_and_duplicates_checked_per_list(self):
        ShoppingItem.objects.create(account=self.account, name="Cheddar", shopping_list=self.groceries)
        self.client.post(reverse("shopping:add_recipe", args=[self.recipe.pk]), {"list": self.costco.pk})
        self.assertEqual(set(self.costco.items.values_list("name", flat=True)), {"Tortillas", "Cheddar"})
        self.assertEqual(self.costco.items.get(name="Tortillas").category, "BAKERY")

    def test_recipe_page_offers_list_picker(self):
        response = self.client.get(reverse("cookbook:recipe_detail", args=[self.recipe.pk]))
        self.assertContains(response, 'aria-label="Add to which list"')
        self.assertContains(response, "Costco")


class GroceriesBackfillMigrationTest(TransactionTestCase):
    """#431 — existing items end up in a "Groceries" list per family."""

    before = [("shopping", "0005_shopping_lists")]

    def test_backfill(self):
        from django.db import connection  # noqa: PLC0415
        from django.db.migrations.executor import MigrationExecutor  # noqa: PLC0415

        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        old = executor.loader.project_state(self.before).apps
        OldUser = old.get_model("auth", "User")
        Account = old.get_model("core", "FamilyAccount")
        OldItem = old.get_model("shopping", "ShoppingItem")

        u1 = OldUser.objects.create(username="mig431a")
        u2 = OldUser.objects.create(username="mig431b")
        a1 = Account.objects.create(name="A", slug="mig-431-a", owner=u1)
        a2 = Account.objects.create(name="B", slug="mig-431-b", owner=u2)
        milk = OldItem.objects.create(account=a1, name="Milk", category="DAIRY")
        eggs = OldItem.objects.create(account=a1, name="Eggs", category="DAIRY")
        bread = OldItem.objects.create(account=a2, name="Bread", category="BAKERY")

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

        from shopping.models import ShoppingList  # noqa: PLC0415

        list_a = ShoppingList.objects.get(account_id=a1.id)
        self.assertEqual((list_a.name, list_a.kind), ("Groceries", "grocery"))
        self.assertEqual(set(ShoppingItem.objects.filter(pk__in=[milk.pk, eggs.pk]).values_list("shopping_list_id", flat=True)), {list_a.pk})
        self.assertEqual(ShoppingItem.objects.get(pk=bread.pk).shopping_list.account_id, a2.id)
        self.assertNotEqual(ShoppingItem.objects.get(pk=bread.pk).shopping_list_id, list_a.pk)


class FreeListCapTest(TestCase):
    """#446 — Free families get 3 lists (Groceries included); Family is unlimited."""

    def setUp(self):
        from shopping.models import FREE_LIST_LIMIT, ShoppingList  # noqa: PLC0415

        self.ShoppingList = ShoppingList
        self.limit = FREE_LIST_LIMIT
        self.user, self.account = _shop_family("capper")
        self.client.login(username="capper", password="pass")
        ShoppingList.default_for(self.account)

    def _create(self, name):
        return self.client.post(reverse("shopping:list_create"), {"name": name, "kind": "checklist", "color": "#64748B"})

    def test_limit_is_three(self):
        self.assertEqual(self.limit, 3)

    def test_free_family_stops_at_the_cap(self):
        self._create("Packing")
        self._create("Costco")
        self.assertEqual(self.ShoppingList.objects.filter(account=self.account).count(), 3)

        page = self.client.get(reverse("shopping:list"))
        self.assertContains(page, 'data-testid="list-limit"')
        self.assertNotContains(page, "+ New List")

        response = self._create("One too many")
        self.assertRedirects(response, reverse("core:upgrade_required"), fetch_redirect_response=False)
        self.assertRedirects(self.client.get(reverse("shopping:list_create")), reverse("core:upgrade_required"),
                             fetch_redirect_response=False)
        self.assertFalse(self.ShoppingList.objects.filter(name="One too many").exists())

    def test_deleting_a_list_makes_room(self):
        self._create("Packing")
        costco = self.ShoppingList.objects.create(account=self.account, name="Costco")
        self.client.post(reverse("shopping:list_delete", args=[costco.pk]))
        self._create("Hardware store")
        self.assertTrue(self.ShoppingList.objects.filter(name="Hardware store").exists())

    def test_family_plan_has_no_cap(self):
        self.account.tier = self.account.TIER_FAMILY
        self.account.save()
        for n in range(5):
            self._create(f"List {n}")
        self.assertEqual(self.ShoppingList.objects.filter(account=self.account).count(), 6)
        self.assertContains(self.client.get(reverse("shopping:list")), "+ New List")

    def test_lists_over_the_cap_are_kept_after_downgrade(self):
        for n in range(4):
            self.ShoppingList.objects.create(account=self.account, name=f"Old {n}")
        page = self.client.get(reverse("shopping:list"))
        self.assertEqual(page.status_code, 200)
        for n in range(4):
            self.assertContains(page, f"Old {n}")
        self.assertRedirects(self._create("New"), reverse("core:upgrade_required"), fetch_redirect_response=False)

    def test_items_still_go_on_existing_lists_at_the_cap(self):
        self._create("Packing")
        self._create("Costco")
        packing = self.ShoppingList.objects.get(name="Packing")
        self.client.post(reverse("shopping:item_create"), {"shopping_list": packing.pk, "name": "Towels"})
        self.assertTrue(ShoppingItem.objects.filter(name="Towels", shopping_list=packing).exists())
