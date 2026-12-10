from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.timezone import localdate
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from core.mixins import AccountScopedMixin, AccountStampMixin, SubscriptionRequiredMixin, get_scoped_object_or_404

from .forms import IngredientForm, RecipeForm, RecipeStepForm
from .models import Ingredient, MealPlan, Recipe, RecipeStep


class RecipeListView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountScopedMixin, ListView):
    model = Recipe
    template_name = "cookbook/recipe_list.html"
    context_object_name = "recipes"

    def get_queryset(self):
        qs = super().get_queryset()
        category = self.request.GET.get("category", "")
        favorites = self.request.GET.get("favorites", "")
        if category:
            qs = qs.filter(category=category)
        if favorites:
            qs = qs.filter(is_family_favorite=True)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["category_choices"] = Recipe.CATEGORY_CHOICES
        context["selected_category"] = self.request.GET.get("category", "")
        context["selected_favorites"] = self.request.GET.get("favorites", "")
        return context


class RecipeDetailView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountScopedMixin, DetailView):
    model = Recipe
    template_name = "cookbook/recipe_detail.html"
    context_object_name = "recipe"

    def get_context_data(self, **kwargs):
        from shopping.models import ShoppingList  # noqa: PLC0415

        context = super().get_context_data(**kwargs)
        # #431 — "Add to Shopping List" can target any of the family's lists.
        context["shopping_lists"] = list(ShoppingList.for_account(self.request.account))
        context["default_shopping_list"] = ShoppingList.default_for(self.request.account)
        return context


class RecipeCreateView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountStampMixin, CreateView):
    model = Recipe
    form_class = RecipeForm
    template_name = "cookbook/recipe_form.html"

    def get_success_url(self):
        return reverse_lazy("cookbook:recipe_detail", kwargs={"pk": self.object.pk})


class RecipeUpdateView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountScopedMixin, UpdateView):
    model = Recipe
    form_class = RecipeForm
    template_name = "cookbook/recipe_form.html"

    def get_success_url(self):
        return reverse_lazy("cookbook:recipe_detail", kwargs={"pk": self.object.pk})


class RecipeDeleteView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountScopedMixin, DeleteView):
    model = Recipe
    template_name = "cookbook/recipe_confirm_delete.html"
    success_url = reverse_lazy("cookbook:recipe_list")


# ── Ingredient CRUD ───────────────────────────────────────────────────────────

class IngredientCreateView(LoginRequiredMixin, SubscriptionRequiredMixin, CreateView):
    model = Ingredient
    form_class = IngredientForm
    template_name = "cookbook/ingredient_form.html"

    def _get_recipe(self):
        return get_scoped_object_or_404(Recipe, self.request.account, pk=self.kwargs["recipe_pk"])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["recipe"] = self._get_recipe()
        return context

    def form_valid(self, form):
        form.instance.recipe = self._get_recipe()
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy("cookbook:recipe_detail", kwargs={"pk": self.kwargs["recipe_pk"]})


class IngredientUpdateView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountScopedMixin, UpdateView):
    model = Ingredient
    form_class = IngredientForm
    template_name = "cookbook/ingredient_form.html"
    account_lookup = "recipe__account"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["recipe"] = self.object.recipe
        return context

    def get_success_url(self):
        return reverse_lazy("cookbook:recipe_detail", kwargs={"pk": self.object.recipe.pk})


class IngredientDeleteView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountScopedMixin, DeleteView):
    model = Ingredient
    template_name = "cookbook/ingredient_confirm_delete.html"
    account_lookup = "recipe__account"

    def get_success_url(self):
        return reverse_lazy("cookbook:recipe_detail", kwargs={"pk": self.object.recipe.pk})


# ── Step CRUD ─────────────────────────────────────────────────────────────────

class StepCreateView(LoginRequiredMixin, SubscriptionRequiredMixin, CreateView):
    model = RecipeStep
    form_class = RecipeStepForm
    template_name = "cookbook/step_form.html"

    def _get_recipe(self):
        return get_scoped_object_or_404(Recipe, self.request.account, pk=self.kwargs["recipe_pk"])

    def get_initial(self):
        recipe = self._get_recipe()
        next_num = (recipe.steps.order_by("-step_number").values_list("step_number", flat=True).first() or 0) + 1
        return {"step_number": next_num}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["recipe"] = self._get_recipe()
        return context

    def form_valid(self, form):
        form.instance.recipe = self._get_recipe()
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy("cookbook:recipe_detail", kwargs={"pk": self.kwargs["recipe_pk"]})


class StepUpdateView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountScopedMixin, UpdateView):
    model = RecipeStep
    form_class = RecipeStepForm
    template_name = "cookbook/step_form.html"
    account_lookup = "recipe__account"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["recipe"] = self.object.recipe
        return context

    def get_success_url(self):
        return reverse_lazy("cookbook:recipe_detail", kwargs={"pk": self.object.recipe.pk})


class StepDeleteView(LoginRequiredMixin, SubscriptionRequiredMixin, AccountScopedMixin, DeleteView):
    model = RecipeStep
    template_name = "cookbook/step_confirm_delete.html"
    account_lookup = "recipe__account"

    def get_success_url(self):
        return reverse_lazy("cookbook:recipe_detail", kwargs={"pk": self.object.recipe.pk})


# ── Meal planning (#370) ────────────────────────────────────────────────────

class MealPlanView(LoginRequiredMixin, SubscriptionRequiredMixin, View):
    """Simple weekly dinner planner — one recipe per day, current week only.
    Recipe/breakfast/lunch aren't exposed in the UI; the model supports them
    for later, but the "What's for Dinner" widget this feeds only ever
    needed dinner."""

    template_name = "cookbook/meal_plan.html"

    def _week_days(self):
        start = localdate() - timedelta(days=localdate().weekday())  # Monday
        return [start + timedelta(days=i) for i in range(7)]

    def _context(self):
        account = self.request.account
        days = self._week_days()
        planned = {
            mp.date: mp.recipe_id
            for mp in MealPlan.objects.filter(account=account, meal_type="dinner", date__in=days)
        }
        return {
            "days": [{"date": d, "recipe_id": planned.get(d)} for d in days],
            "recipes": Recipe.objects.filter(account=account),
        }

    def get(self, request):
        return render(request, self.template_name, self._context())

    def post(self, request):
        account = request.account
        date_str = request.POST.get("date")
        recipe_id = request.POST.get("recipe")

        if date_str and date_str in {d.isoformat() for d in self._week_days()}:
            if recipe_id:
                recipe = get_scoped_object_or_404(Recipe, account, pk=recipe_id)
                MealPlan.objects.update_or_create(
                    account=account, date=date_str, meal_type="dinner", defaults={"recipe": recipe},
                )
            else:
                MealPlan.objects.filter(account=account, date=date_str, meal_type="dinner").delete()
            messages.success(request, "Meal plan updated.")

        return redirect("cookbook:meal_plan")
