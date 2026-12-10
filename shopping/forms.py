from django import forms

from .models import ShoppingItem, ShoppingList, _guess_category

_INPUT = (
    "mt-1 block w-full rounded-lg border border-gray-300 px-3 py-2 text-sm "
    "shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
)
_SELECT = (
    "mt-1 block w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm "
    "shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
)


class ShoppingItemForm(forms.ModelForm):
    class Meta:
        model = ShoppingItem
        fields = ["shopping_list", "name", "quantity", "unit", "category"]
        widgets = {
            "shopping_list": forms.Select(attrs={"class": _SELECT}),
            "name": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Chicken breast"}),
            "quantity": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. 2, 1/2, a handful"}),
            "unit": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. lbs, cups, oz"}),
            "category": forms.Select(attrs={"class": _SELECT}),
        }
        labels = {"shopping_list": "List", "category": "Aisle"}
        help_texts = {"category": "Grocery lists only. Leave blank to sort it automatically."}

    def __init__(self, *args, account=None, **kwargs):
        super().__init__(*args, **kwargs)
        lists = ShoppingList.for_account(account) if account else ShoppingList.objects.none()
        self.fields["shopping_list"].queryset = lists
        self.fields["shopping_list"].required = False
        self.fields["category"].required = False
        self.fields["category"].choices = [("", "— Automatic —"), *ShoppingItem.CATEGORY_CHOICES]
        self.fields["shopping_list"].empty_label = None
        self.account = account
        if not self.initial.get("shopping_list") and not self.instance.shopping_list_id and account:
            self.initial["shopping_list"] = ShoppingList.default_for(account).pk

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("category") and cleaned.get("name"):
            cleaned["category"] = _guess_category(cleaned["name"])
        return cleaned

    def clean_shopping_list(self):
        # Not posted (older clients, the plain add form) = the default list.
        chosen = self.cleaned_data.get("shopping_list")
        if chosen is None and self.account:
            chosen = self.instance.shopping_list if self.instance.shopping_list_id else ShoppingList.default_for(self.account)
        return chosen


class ShoppingListForm(forms.ModelForm):
    color = forms.RegexField(
        regex=r"^#[0-9A-Fa-f]{6}$",
        required=False,
        widget=forms.TextInput(attrs={"type": "color", "class": "mt-1 h-10 w-16 cursor-pointer rounded border border-gray-300"}),
        error_messages={"invalid": "Pick a color."},
    )

    class Meta:
        model = ShoppingList
        fields = ["name", "kind", "emoji", "color"]
        widgets = {
            "name": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Costco, Beach trip packing"}),
            "kind": forms.RadioSelect,
            "emoji": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. 🏖️", "maxlength": 8}),
        }
        labels = {"kind": "Type", "emoji": "Emoji (optional)", "color": "Color (optional)"}
