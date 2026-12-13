"""#432 — wall-display mode.

Two halves:
- /display/devices/ — parents add, re-code and remove displays (normal login).
- everything else under /display/ — the tablet itself, signed in only by its
  device token (display.auth). It can read the family's day and tick off
  chores, routine steps and list items, nothing more.
"""

import json

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_time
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
from .models import MAX_DEVICES, DisplayDevice, Photo
from .photos import ACCEPTED, MAX_PHOTOS, MAX_UPLOAD_BYTES, PhotoError, save_photo

PANELS = [("today", "Today", "🏠"), ("week", "Week", "📅"), ("chores", "Chores", "✅"),
          ("lists", "Lists", "🛒"), ("meals", "Meals", "🍽️")]
PANEL_NAMES = {p[0] for p in PANELS}


# ── The tablet ────────────────────────────────────────────────────────────

def display_config(device):
    """What the tablet's script needs for the screensaver and sleep hours.
    Sent with the page and again with every panel refresh (HX-Trigger), so a
    parent's change reaches the screen within a minute."""
    return {
        "screensaverMinutes": device.screensaver_minutes,
        "sleepStart": device.sleep_start.strftime("%H:%M") if device.has_sleep_hours else None,
        "sleepEnd": device.sleep_end.strftime("%H:%M") if device.has_sleep_hours else None,
        "photoCount": Photo.objects.filter(account=device.account).count(),
        "photosUrl": reverse("display:photos_json"),
    }


@device_required
def home(request):
    account = request.display_account
    context = data.panel_context("today", account, request)
    context.update(account=account, device=request.display_device, panels=PANELS,
                   display_config=display_config(request.display_device))
    response = render(request, "display/home.html", context)
    # Slide the cookie's expiry forward so a display used daily never expires.
    set_device_cookie(response, request.COOKIES[COOKIE_NAME])
    return response


@device_required
def panel(request, name):
    if name not in PANEL_NAMES:
        raise Http404
    context = data.panel_context(name, request.display_account, request)
    response = render(request, f"display/_panel_{name}.html", context)
    response["HX-Trigger"] = json.dumps({"displayConfig": display_config(request.display_device)})
    return response


@device_required
def photos_json(request):
    """The screensaver's playlist: the family's photo URLs (the tablet shuffles)."""
    ids = Photo.objects.filter(account=request.display_account).values_list("pk", flat=True)
    return JsonResponse({"photos": [reverse("display:photo_file", args=[pk, "full"]) for pk in ids]})


def photo_file(request, pk, size):
    """Streams one private photo. Only to this family's paired display or a
    parent signed in to this family; everyone else gets a 404."""
    if size not in ("full", "thumb"):
        raise Http404
    device = current_device(request)
    if device is not None and device.account.has_family_access:
        account = device.account
    elif request.user.is_authenticated and can_manage(request) and request.account.has_family_access:
        account = request.account
    else:
        raise Http404
    photo = get_object_or_404(Photo, pk=pk, account=account)
    field = photo.image if size == "full" else photo.thumbnail
    try:
        handle = field.open("rb")
    except FileNotFoundError:
        raise Http404 from None
    response = FileResponse(handle, content_type="image/jpeg")
    # Private: browsers may keep it, shared caches may not.
    response["Cache-Control"] = "private, max-age=86400"
    return response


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
            "photo_count": Photo.objects.filter(account=request.account).count(),
            "screensaver_choices": DisplayDevice.SCREENSAVER_CHOICES,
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


class DeviceSettingsView(_DeviceActionView):
    """#433 — screensaver delay and overnight dark hours for one display."""

    def post(self, request, pk):
        device = self.device(request, pk)
        try:
            minutes = int(request.POST.get("screensaver_minutes", device.screensaver_minutes))
        except ValueError:
            minutes = device.screensaver_minutes
        if minutes not in dict(DisplayDevice.SCREENSAVER_CHOICES):
            minutes = device.screensaver_minutes
        device.screensaver_minutes = minutes
        if request.POST.get("sleep_on"):
            start = parse_time(request.POST.get("sleep_start") or "")
            end = parse_time(request.POST.get("sleep_end") or "")
            if start is None or end is None or start == end:
                messages.error(request, "Pick when the screen should go dark and when it should come back.")
                return redirect("display:devices")
            device.sleep_start, device.sleep_end = start, end
        else:
            device.sleep_start = device.sleep_end = None
        device.save(update_fields=["screensaver_minutes", "sleep_start", "sleep_end"])
        messages.success(request, f"Saved settings for “{device.name}”. The screen picks them up within a minute.")
        return redirect("display:devices")


class DeviceRevokeView(_DeviceActionView):
    def post(self, request, pk):
        device = self.device(request, pk)
        name = device.name
        device.delete()
        messages.success(request, f"Removed “{name}”. That screen is signed out the next time it refreshes.")
        return redirect("display:devices")


# ── Parents: screensaver photos (#433) ────────────────────────────────────

@method_decorator(ratelimit(key="user", rate="20/m", method="POST", block=True), name="post")
class PhotoListView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, View):
    template_name = "display/photos.html"

    def get(self, request):
        photos = Photo.objects.filter(account=request.account)
        return render(request, self.template_name, {
            "photos": photos, "count": photos.count(), "max_photos": MAX_PHOTOS,
            "max_mb": MAX_UPLOAD_BYTES // (1024 * 1024), "accepted": ACCEPTED,
        })

    def post(self, request):
        uploads = request.FILES.getlist("photos")
        if not uploads:
            messages.error(request, "Choose one or more photos to add.")
            return redirect("display:photos")
        room = MAX_PHOTOS - Photo.objects.filter(account=request.account).count()
        added, problems = 0, []
        for upload in uploads:
            if added >= room:
                problems.append(f"You can keep up to {MAX_PHOTOS} photos. Delete some to add more.")
                break
            try:
                save_photo(request.account, upload, request.user)
                added += 1
            except PhotoError as exc:
                problems.append(str(exc))
        if added:
            messages.success(request, f"Added {added} photo{'s' if added != 1 else ''}.")
        for problem in problems:
            messages.error(request, problem)
        return redirect("display:photos")


class PhotoDeleteView(LoginRequiredMixin, SubscriptionRequiredMixin, ParentOnlyMixin, View):
    def post(self, request, pk):
        get_object_or_404(Photo, pk=pk, account=request.account).delete()
        messages.success(request, "Photo deleted.")
        return redirect("display:photos")
