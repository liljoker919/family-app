"""#432 — wall-display mode.

Two halves:
- /display/devices/ — parents add, re-code and remove displays (normal login).
- everything else under /display/ — the tablet itself, signed in only by its
  device token (display.auth). It can read the family's day and tick off
  chores, routine steps and list items, nothing more.
"""

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.http import require_POST
from django_ratelimit.decorators import ratelimit

from chores import stars as star_rules
from chores.models import Chore, ChoreCompletion, RoutineStep, RoutineStepCompletion, StarEntry
from core.mixins import SubscriptionRequiredMixin
from core.models import FamilyMember
from core.permissions import can_manage
from shopping.models import ShoppingItem

from . import data
from .auth import COOKIE_NAME, current_device, device_required, set_device_cookie
from .models import MAX_DEVICES, DisplayDevice

PANELS = [("today", "Today", "🏠"), ("week", "Week", "📅"), ("chores", "Chores", "✅"),
          ("lists", "Lists", "🛒"), ("meals", "Meals", "🍽️")]
PANEL_NAMES = {p[0] for p in PANELS}


# ── The tablet ────────────────────────────────────────────────────────────

@device_required
def home(request):
    account = request.display_account
    context = data.panel_context("today", account, request)
    context.update(account=account, device=request.display_device, panels=PANELS)
    response = render(request, "display/home.html", context)
    # Slide the cookie's expiry forward so a display used daily never expires.
    set_device_cookie(response, request.COOKIES[COOKIE_NAME])
    return response


@device_required
def panel(request, name):
    if name not in PANEL_NAMES:
        raise Http404
    context = data.panel_context(name, request.display_account, request)
    return render(request, f"display/_panel_{name}.html", context)


@method_decorator(ratelimit(key="ip", rate="10/m", method="POST", block=True), name="post")
class PairView(View):
    """The tablet enters the code a parent got on the Displays page."""

    template_name = "display/pair.html"

    def get(self, request):
        if current_device(request) is not None:
            return redirect("display:home")
        return render(request, self.template_name)

    def post(self, request):
        device = DisplayDevice.for_code(request.POST.get("code"))
        if device is None or not device.account.has_family_access:
            return render(request, self.template_name, {
                "error": "That code didn't work. Codes last 15 minutes; get a new one on the Displays page.",
                "code": request.POST.get("code", ""),
            }, status=400)
        # This screen is a display now, not anyone's login.
        if request.user.is_authenticated:
            logout(request)
        raw = device.pair()
        response = redirect("display:home")
        set_device_cookie(response, raw)
        return response


def _today_only(day):
    if day != timezone.localdate():
        raise PermissionDenied("The display ticks off today only.")


@require_POST
@device_required
def tick_chore(request, pk):
    account = request.display_account
    chore = get_object_or_404(Chore, pk=pk, account=account, is_active=True)
    member = get_object_or_404(FamilyMember, pk=request.POST.get("member"), account=account)
    today = timezone.localdate()
    if not chore.assignees.filter(pk=member.pk).exists() or not chore.is_due_on(today):
        raise Http404

    if request.POST.get("done") == "1":
        completion, created = ChoreCompletion.objects.get_or_create(chore=chore, member=member, date=today)
        if created:
            star_rules.award_for_completion(completion)
    else:
        ChoreCompletion.objects.filter(chore=chore, member=member, date=today).delete()

    column = next(c for c in data.chore_columns(account, today) if c["member"].pk == member.pk)
    column["stars"] = StarEntry.balance(member)
    return render(request, "display/_chore_column.html", {"column": column})


@require_POST
@device_required
def tick_step(request, pk):
    step = get_object_or_404(RoutineStep.objects.select_related("routine__member"), pk=pk,
                             routine__account=request.display_account)
    routine = step.routine
    today = timezone.localdate()
    if not routine.is_due_on(today):
        raise Http404
    finished_now = False
    if request.POST.get("done") == "1":
        RoutineStepCompletion.objects.get_or_create(step=step, date=today)
        finished_now = True
    else:
        RoutineStepCompletion.objects.filter(step=step, date=today).delete()

    done = set(RoutineStepCompletion.objects.filter(step__routine=routine, date=today)
               .values_list("step_id", flat=True))
    card = data.routine_card(routine, [{"step": s, "done": s.pk in done} for s in routine.steps.all()])
    card["just_finished"] = finished_now and card["all_done"] and routine.celebrate
    return render(request, "display/_routine.html", {"card": card})


@require_POST
@device_required
def tick_item(request, pk):
    item = get_object_or_404(ShoppingItem, pk=pk, account=request.display_account)
    item.checked = request.POST.get("done") == "1"
    item.save(update_fields=["checked"])
    return render(request, "display/_item.html", {"item": item})


# ── Parents: manage displays ──────────────────────────────────────────────

class ParentOnlyMixin:
    def dispatch(self, request, *args, **kwargs):
        if not can_manage(request):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class DeviceListView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, View):
    template_name = "display/devices.html"

    def get(self, request):
        devices = DisplayDevice.objects.filter(account=request.account).select_related("created_by")
        return render(request, self.template_name, {
            "devices": devices, "can_add": devices.count() < MAX_DEVICES, "max_devices": MAX_DEVICES,
            "pair_url": request.build_absolute_uri("/display/"),
        })

    def post(self, request):
        """Add a display and show its pairing code."""
        name = (request.POST.get("name") or "").strip()[:60] or "Kitchen display"
        if DisplayDevice.objects.filter(account=request.account).count() >= MAX_DEVICES:
            messages.error(request, f"You can have up to {MAX_DEVICES} displays. Remove one first.")
            return redirect("display:devices")
        device = DisplayDevice(account=request.account, name=name, created_by=request.user)
        device.new_code()
        device.save()
        messages.success(request, f"Added “{device.name}”. Enter the code on the tablet to finish.")
        return redirect("display:devices")


class _DeviceActionView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, View):
    def device(self, request, pk):
        return get_object_or_404(DisplayDevice, pk=pk, account=request.account)


class DeviceNewCodeView(_DeviceActionView):
    """A fresh code: for an expired one, or to move a display to a new tablet
    (pairing again signs out the old screen)."""

    def post(self, request, pk):
        device = self.device(request, pk)
        device.new_code()
        device.save(update_fields=["pairing_code", "pairing_expires_at"])
        return redirect("display:devices")


class DeviceRevokeView(_DeviceActionView):
    def post(self, request, pk):
        device = self.device(request, pk)
        name = device.name
        device.delete()
        messages.success(request, f"Removed “{name}”. That screen is signed out the next time it refreshes.")
        return redirect("display:devices")
