from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, TemplateView, UpdateView

from core.mixins import AccountScopedMixin, AccountStampMixin, get_scoped_object_or_404

from .forms import ShoppingItemForm, ShoppingListForm
from .models import FREE_LIST_LIMIT, ShoppingItem, ShoppingList, _guess_category


def _list_url(shopping_list):
    return reverse("shopping:list_detail", args=[shopping_list.pk])


def _target_list(request):
    """The list a POST names (scoped to the family), else the default one."""
    list_id = request.POST.get("list") or request.GET.get("list")
    if list_id:
        try:
            return ShoppingList.objects.get(account=request.account, pk=int(list_id))
        except (ValueError, ShoppingList.DoesNotExist):
            raise Http404("No such list") from None
    return ShoppingList.default_for(request.account)


# ── Lists ─────────────────────────────────────────────────────────────────────

class ShoppingListView(LoginRequiredMixin, TemplateView):
    """/shopping/ shows the default list; /shopping/lists/<pk>/ a given one.
    Tabs across the top switch between all of the family's lists."""

    template_name = "shopping/shopping_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        account = self.request.account
        if not account:
            context.update(lists=[], current=None, items=[])
            return context
        lists = list(ShoppingList.for_account(account))
        if "pk" in kwargs:
            current = next((sl for sl in lists if sl.pk == kwargs["pk"]), None)
            if current is None:
                raise Http404("No such list")
        else:
            current = ShoppingList.default_for(account)
        items = current.items.select_related("source_recipe")
        if current.is_grocery:
            items = items.order_by("category", "name")
        else:
            items = items.order_by("checked", "added_at", "id")
        context.update(lists=lists, current=current, items=list(items))
        context["can_add_list"] = ShoppingList.can_add(account)
        context["free_list_limit"] = FREE_LIST_LIMIT
        context["checked_count"] = sum(1 for i in context["items"] if i.checked)
        return context


class ListCreateView(LoginRequiredMixin, AccountStampMixin, CreateView):
    model = ShoppingList
    form_class = ShoppingListForm
    template_name = "shopping/list_form.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.account and not ShoppingList.can_add(request.account):
            messages.info(
                request,
                f"The Free plan includes {FREE_LIST_LIMIT} lists. Upgrade to Family for as many as you like.",
            )
            return redirect("core:upgrade_required")
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        return {"kind": ShoppingList.KIND_CHECKLIST, "color": "#64748B"}

    def get_success_url(self):
        return _list_url(self.object)


class ListUpdateView(LoginRequiredMixin, AccountScopedMixin, UpdateView):
    model = ShoppingList
    form_class = ShoppingListForm
    template_name = "shopping/list_form.html"

    def get_success_url(self):
        return _list_url(self.object)


class ListDeleteView(LoginRequiredMixin, AccountScopedMixin, DeleteView):
    model = ShoppingList
    template_name = "shopping/list_confirm_delete.html"

    def get_success_url(self):
        return reverse("shopping:list")


class ListMoveView(LoginRequiredMixin, View):
    """Swap a list with its neighbour in the tab order."""

    def post(self, request, pk, direction):
        if direction not in ("left", "right"):
            raise Http404("Unknown direction")
        lists = list(ShoppingList.objects.filter(account=request.account))
        index = next((i for i, sl in enumerate(lists) if sl.pk == pk), None)
        if index is None:
            raise Http404("No such list")
        other = index - 1 if direction == "left" else index + 1
        if 0 <= other < len(lists):
            lists[index], lists[other] = lists[other], lists[index]
            with transaction.atomic():
                for position, sl in enumerate(lists, start=1):
                    if sl.sort_order != position:
                        ShoppingList.objects.filter(pk=sl.pk).update(sort_order=position)
        return redirect(_list_url(lists[other] if 0 <= other < len(lists) else lists[index]))


@login_required
@require_POST
def reset_list(request, pk):
    """Checklists: "Uncheck all" (reuse a packing list) or "Remove checked"."""
    shopping_list = get_scoped_object_or_404(ShoppingList, request.account, pk=pk)
    action = request.POST.get("action")
    if action == "uncheck":
        shopping_list.items.filter(checked=True).update(checked=False)
    elif action == "remove_checked":
        removed, _ = shopping_list.items.filter(checked=True).delete()
        if removed:
            messages.success(request, f"Removed {removed} checked item{'s' if removed != 1 else ''}.")
    return redirect(_list_url(shopping_list))


# ── Items ─────────────────────────────────────────────────────────────────────

class _ItemFormMixin:
    model = ShoppingItem
    form_class = ShoppingItemForm
    template_name = "shopping/item_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["account"] = self.request.account
        return kwargs

    def get_success_url(self):
        return _list_url(self.object.shopping_list)


class ShoppingItemCreateView(LoginRequiredMixin, _ItemFormMixin, AccountStampMixin, CreateView):
    def get_initial(self):
        initial = super().get_initial()
        list_id = self.request.GET.get("list")
        if list_id and self.request.account:
            found = ShoppingList.objects.filter(account=self.request.account, pk=list_id if list_id.isdigit() else 0).first()
            if found:
                initial["shopping_list"] = found.pk
        return initial

    def form_valid(self, form):
        messages.success(self.request, f'Added "{form.instance.name}" to {form.instance.shopping_list}.')
        return super().form_valid(form)


class ShoppingItemUpdateView(LoginRequiredMixin, AccountScopedMixin, _ItemFormMixin, UpdateView):
    pass


class ShoppingItemDeleteView(LoginRequiredMixin, AccountScopedMixin, DeleteView):
    model = ShoppingItem
    template_name = "shopping/item_confirm_delete.html"

    def get_success_url(self):
        return _list_url(self.object.shopping_list) if self.object.shopping_list_id else reverse("shopping:list")


@login_required
@require_POST
def toggle_item(request, pk):
    """Tick or untick a checklist item. HTMX swaps just the row."""
    item = get_scoped_object_or_404(ShoppingItem, request.account, pk=pk)
    item.checked = not item.checked
    item.save(update_fields=["checked"])
    if request.headers.get("HX-Request") == "true":
        return render(request, "shopping/_item_row.html", {"item": item, "current": item.shopping_list})
    return redirect(_list_url(item.shopping_list))


@login_required
def add_recipe_ingredients(request, recipe_pk):
    from cookbook.models import Recipe
    recipe = get_scoped_object_or_404(Recipe, request.account, pk=recipe_pk)

    if request.method == "POST":
        target = _target_list(request)
        ingredients = recipe.ingredients.all()
        existing_names = {n.lower() for n in target.items.values_list("name", flat=True)}
        added = 0
        skipped = 0
        for ing in ingredients:
            if ing.name.lower() in existing_names:
                skipped += 1
                continue
            qty = str(ing.quantity).rstrip("0").rstrip(".") if ing.quantity else ""
            unit = ""
            if ing.unit and ing.unit not in ("OTHER", "TO_TASTE"):
                unit = ing.get_unit_display().lower()
            ShoppingItem.objects.create(
                account=request.account,
                shopping_list=target,
                name=ing.name,
                quantity=qty,
                unit=unit,
                category=_guess_category(ing.name),
                source_recipe=recipe,
            )
            existing_names.add(ing.name.lower())
            added += 1

        if added:
            plural = "s" if added != 1 else ""
            msg = f'Added {added} ingredient{plural} from "{recipe.title}" to {target}.'
            if skipped:
                msg += f" {skipped} already on the list were skipped."
            messages.success(request, msg)
        else:
            messages.info(request, f'All ingredients from "{recipe.title}" are already on {target}.')

    # Lets the dashboard's dinner widget (#325) post here and land back on
    # /dashboard/ instead of always bouncing to the recipe detail page.
    next_url = request.POST.get("next")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return redirect(next_url)
    return redirect("cookbook:recipe_detail", pk=recipe_pk)


@login_required
def quick_add_item(request):
    """#370 — the dashboard's "type item, press Enter" quick-add box. Only
    needs a name; #431 adds an optional target list (default Groceries)."""
    from core.dashboard_data import _shopping_items  # noqa: PLC0415

    target = None
    if request.method == "POST" and request.account:
        target = _target_list(request)
        name = request.POST.get("name", "").strip()
        if name:
            ShoppingItem.objects.create(
                account=request.account, shopping_list=target, name=name, category=_guess_category(name),
            )

    if request.headers.get("HX-Request") == "true":
        return render(request, "core/_shopping_items.html", _shopping_items(request.account, target))
    return redirect("core:dashboard")


@login_required
def dashboard_widget(request):
    """The dashboard list widget for the list picked in its dropdown."""
    from core.dashboard_data import _shopping_items  # noqa: PLC0415

    target = _target_list(request) if request.account else None
    return render(request, "core/_shopping_items.html", _shopping_items(request.account, target))
