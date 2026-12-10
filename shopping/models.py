from django.db import models


_CATEGORY_KEYWORDS = {
    "PRODUCE": ["apple", "banana", "carrot", "celery", "garlic", "ginger", "lemon", "lettuce",
                "lime", "onion", "pepper", "potato", "spinach", "tomato", "cucumber", "broccoli",
                "zucchini", "mushroom", "avocado", "berry", "grape", "mango", "orange", "herb",
                "basil", "cilantro", "parsley", "thyme", "rosemary", "scallion", "shallot"],
    "MEAT": ["beef", "chicken", "pork", "turkey", "salmon", "shrimp", "tuna", "lamb", "bacon",
             "sausage", "ham", "steak", "ground", "fillet", "breast", "thigh", "wing", "rib",
             "brisket", "chorizo", "pepperoni", "prosciutto", "anchov"],
    "DAIRY": ["butter", "cheese", "cream", "egg", "milk", "yogurt", "sour cream", "cheddar",
              "mozzarella", "parmesan", "ricotta", "feta", "brie", "whipping", "half and half",
              "buttermilk", "ghee"],
    "BAKERY": ["bread", "bun", "roll", "tortilla", "wrap", "pita", "bagel", "baguette",
               "crouton", "breadcrumb"],
    "FROZEN": ["frozen", "ice cream", "popsicle"],
    "HOUSEHOLD": ["soap", "detergent", "paper", "towel", "tissue", "bleach", "sponge",
                  "bag", "wrap", "foil", "parchment"],
}


def _guess_category(name: str) -> str:
    lower = name.lower()
    for category, keywords in _CATEGORY_KEYWORDS.items():
        if any(kw in lower for kw in keywords):
            return category
    return "PANTRY"


# Lists a Free-plan family can have, the default Groceries list included (#446).
FREE_LIST_LIMIT = 3


class ShoppingList(models.Model):
    """#431 — a named list. Grocery lists group items by aisle (with the
    keyword auto-categorizer); checklists are plain tick-box lists for
    packing, errands or to-dos, and can be unticked to reuse."""

    KIND_GROCERY = "grocery"
    KIND_CHECKLIST = "checklist"
    KIND_CHOICES = [
        (KIND_GROCERY, "Grocery list (sorted by aisle)"),
        (KIND_CHECKLIST, "Checklist (tick items off)"),
    ]
    DEFAULT_NAME = "Groceries"

    account = models.ForeignKey("core.FamilyAccount", on_delete=models.CASCADE, related_name="shopping_lists")
    name = models.CharField(max_length=60)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=KIND_GROCERY)
    color = models.CharField(max_length=7, blank=True)
    emoji = models.CharField(max_length=8, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.name

    @property
    def is_grocery(self):
        return self.kind == self.KIND_GROCERY

    def save(self, *args, **kwargs):
        if self._state.adding and not self.sort_order and self.account_id:
            last = (
                ShoppingList.objects.filter(account_id=self.account_id)
                .order_by("-sort_order").values_list("sort_order", flat=True).first()
            )
            self.sort_order = (last or 0) + 1
        super().save(*args, **kwargs)

    @classmethod
    def default_for(cls, account):
        """Where items go when no list is picked: the family's first grocery
        list, created as "Groceries" if they have none."""
        found = cls.objects.filter(account=account, kind=cls.KIND_GROCERY).first()
        if found is None:
            found = cls.objects.create(account=account, name=cls.DEFAULT_NAME, kind=cls.KIND_GROCERY)
        return found

    @classmethod
    def for_account(cls, account):
        """All of a family's lists, making sure the default one exists."""
        cls.default_for(account)
        return cls.objects.filter(account=account)

    @classmethod
    def can_add(cls, account):
        """Free families get FREE_LIST_LIMIT lists in total (#446); the
        Family plan has no cap. Lists made before the cap stay put, they
        just can't add more until they're under it again."""
        if not account:
            return False
        if account.tier == account.TIER_FAMILY:
            return True
        return cls.objects.filter(account=account).count() < FREE_LIST_LIMIT


class ShoppingItem(models.Model):
    account = models.ForeignKey(
        "core.FamilyAccount",
        on_delete=models.CASCADE,
        related_name="shopping_items",
    )
    CATEGORY_CHOICES = [
        ("PRODUCE", "Produce"),
        ("MEAT", "Meat & Seafood"),
        ("DAIRY", "Dairy & Eggs"),
        ("BAKERY", "Bakery"),
        ("FROZEN", "Frozen"),
        ("PANTRY", "Pantry"),
        ("HOUSEHOLD", "Household"),
        ("OTHER", "Other"),
    ]

    name = models.CharField(max_length=200)
    quantity = models.CharField(max_length=20, blank=True)
    unit = models.CharField(max_length=20, blank=True)
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default="PANTRY")
    source_recipe = models.ForeignKey(
        "cookbook.Recipe",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="shopping_items",
    )
    added_at = models.DateTimeField(auto_now_add=True)
    # #431 — nullable only until every row is backfilled (expand/contract);
    # new items always get a list.
    shopping_list = models.ForeignKey(
        ShoppingList, null=True, blank=True, on_delete=models.CASCADE, related_name="items",
    )
    checked = models.BooleanField(default=False)

    class Meta:
        ordering = ["category", "name"]

    def save(self, *args, **kwargs):
        # Anything created without a list (admin, older code paths) lands on
        # the family's default list rather than being invisible.
        if self.shopping_list_id is None and self.account_id:
            self.shopping_list = ShoppingList.default_for(self.account)
        super().save(*args, **kwargs)

    def __str__(self):
        parts = []
        if self.quantity:
            parts.append(self.quantity)
        if self.unit:
            parts.append(self.unit)
        parts.append(self.name)
        return " ".join(parts)
