"""#432 — wall-display mode: pairing, the device's limited reach, ticking,
revoking, and the parents' Displays page."""

import datetime

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from chores.models import Chore, ChoreCompletion, Routine, RoutineStep, RoutineStepCompletion, StarEntry
from cookbook.models import MealPlan, Recipe
from core.models import FamilyAccount, FamilyMember, FamilyMembership
from shopping.models import ShoppingItem, ShoppingList

from .auth import COOKIE_NAME
from .models import MAX_DEVICES, DisplayDevice, hash_token

User = get_user_model()


def make_family(username, tier=FamilyAccount.TIER_FAMILY):
    user = User.objects.create_user(username=username, password="pw-12345!")
    account = FamilyAccount.objects.create(name=f"{username} family", slug=username, owner=user, tier=tier,
                                           onboarding_complete=True)
    FamilyMembership.objects.create(account=account, user=user, role="owner")
    return user, account


def pending_device(account, name="Kitchen"):
    device = DisplayDevice(account=account, name=name)
    device.new_code()
    device.save()
    return device


class DisplayTestCase(TestCase):
    def setUp(self):
        cache.clear()  # pairing is rate-limited per IP
        self.parent, self.account = make_family("parent")
        self.today = timezone.localdate()

    def pair_client(self, account=None):
        """A test client holding a paired device's cookie, like the tablet."""
        device = pending_device(account or self.account)
        raw = device.pair()
        self.client.cookies[COOKIE_NAME] = raw
        device.refresh_from_db()
        return device


class PairingTests(DisplayTestCase):
    def test_code_pairs_device_sets_cookie_and_signs_out_parent(self):
        device = pending_device(self.account)
        self.client.force_login(self.parent)

        response = self.client.post(reverse("display:pair"), {"code": device.pairing_code.lower()})

        self.assertRedirects(response, reverse("display:home"), fetch_redirect_response=False)
        raw = response.cookies[COOKIE_NAME].value
        self.assertTrue(response.cookies[COOKIE_NAME]["httponly"])
        device.refresh_from_db()
        self.assertEqual(device.token_hash, hash_token(raw))
        self.assertNotEqual(device.token_hash, raw)  # only the hash is stored
        self.assertEqual(device.pairing_code, "")
        self.assertIsNotNone(device.paired_at)
        # The parent's session in this browser is gone.
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_code_works_once(self):
        device = pending_device(self.account)
        code = device.pairing_code
        self.client.post(reverse("display:pair"), {"code": code})
        self.client.cookies.clear()
        response = self.client.post(reverse("display:pair"), {"code": code})
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(COOKIE_NAME, response.cookies)

    def test_expired_or_wrong_code_is_refused(self):
        device = pending_device(self.account)
        device.pairing_expires_at = timezone.now() - datetime.timedelta(seconds=1)
        device.save()
        for code in (device.pairing_code, "ZZZZZZ", ""):
            response = self.client.post(reverse("display:pair"), {"code": code})
            self.assertEqual(response.status_code, 400)
            self.assertContains(response, "That code didn", status_code=400)

    def test_free_family_cannot_pair(self):
        _user, free = make_family("freebie", tier=FamilyAccount.TIER_FREE)
        device = pending_device(free)
        response = self.client.post(reverse("display:pair"), {"code": device.pairing_code})
        self.assertEqual(response.status_code, 400)

    def test_pairing_is_rate_limited(self):
        for _ in range(10):
            self.client.post(reverse("display:pair"), {"code": "WRONG1"})
        response = self.client.post(reverse("display:pair"), {"code": "WRONG1"})
        self.assertEqual(response.status_code, 403)

    def test_paired_screen_skips_the_code_page(self):
        self.pair_client()
        self.assertRedirects(self.client.get(reverse("display:pair")), reverse("display:home"))

    def test_new_code_repairs_and_signs_out_old_screen(self):
        device = self.pair_client()
        old_cookie = self.client.cookies[COOKIE_NAME].value
        device.new_code()
        device.save()
        device.pair()
        self.client.cookies[COOKIE_NAME] = old_cookie
        self.assertRedirects(self.client.get(reverse("display:home")), reverse("display:pair"),
                             fetch_redirect_response=False)


class DeviceAccessTests(DisplayTestCase):
    def test_home_needs_a_device(self):
        self.assertRedirects(self.client.get(reverse("display:home")), reverse("display:pair"))

    def test_parent_login_alone_is_not_a_device(self):
        self.client.force_login(self.parent)
        self.assertRedirects(self.client.get(reverse("display:home")), reverse("display:pair"))

    def test_home_shows_family_and_refreshes_cookie(self):
        device = self.pair_client()
        response = self.client.get(reverse("display:home"))
        self.assertContains(response, self.account.name)
        self.assertContains(response, 'data-testid="panel-today"')
        self.assertIn(COOKIE_NAME, response.cookies)
        self.assertGreater(response.cookies[COOKIE_NAME]["max-age"], 300 * 24 * 3600)
        device.refresh_from_db()
        self.assertIsNotNone(device.last_seen_at)

    def test_device_cannot_reach_anything_but_display(self):
        self.pair_client()
        login = reverse("login")
        for name in ("core:dashboard", "core:profile", "core:account_delete", "core:manage_subscription",
                     "core:data_export", "core:member_list", "chores:chart", "chores:manage",
                     "shopping:list", "display:devices"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302, name)
            self.assertTrue(response["Location"].startswith(login), name)
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])

    def test_removed_device_is_signed_out_on_next_load(self):
        device = self.pair_client()
        device.delete()
        response = self.client.get(reverse("display:home"))
        self.assertRedirects(response, reverse("display:pair"), fetch_redirect_response=False)
        self.assertEqual(response.cookies[COOKIE_NAME].value, "")  # cookie cleared

    def test_removed_device_poll_redirects_whole_screen(self):
        device = self.pair_client()
        device.delete()
        response = self.client.get(reverse("display:panel", args=["today"]), HTTP_HX_REQUEST="true")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["HX-Redirect"], reverse("display:pair"))

    def test_display_pauses_when_family_plan_ends(self):
        self.pair_client()
        self.account.tier = FamilyAccount.TIER_FREE
        self.account.save()
        response = self.client.get(reverse("display:home"))
        self.assertContains(response, "This display is paused")
        response = self.client.get(reverse("display:panel", args=["today"]), HTTP_HX_REQUEST="true")
        self.assertEqual(response["HX-Redirect"], reverse("display:home"))

    def test_comped_family_gets_display(self):
        self.account.tier = FamilyAccount.TIER_FREE
        self.account.comped = True
        self.account.save()
        self.pair_client()
        self.assertContains(self.client.get(reverse("display:home")), 'data-testid="panel-today"')

    def test_kid_login_in_same_browser_does_not_block_display(self):
        kid = User.objects.create_user(username="kid", password="pw-12345!")
        FamilyMembership.objects.create(account=self.account, user=kid, role="student")
        self.pair_client()
        self.client.force_login(kid)
        self.assertEqual(self.client.get(reverse("display:home")).status_code, 200)

    def test_unknown_panel_404s(self):
        self.pair_client()
        self.assertEqual(self.client.get(reverse("display:panel", args=["admin"])).status_code, 404)


class PanelTests(DisplayTestCase):
    def setUp(self):
        super().setUp()
        self.sam = FamilyMember.objects.create(account=self.account, name="Sam", is_kid=True)
        self.chore = Chore.objects.create(account=self.account, title="Feed dog", start_date=self.today, stars=2)
        self.chore.assignees.set([self.sam])
        self.pair_client()

    def panel(self, name, **params):
        return self.client.get(reverse("display:panel", args=[name]), params)

    def test_every_panel_renders(self):
        for name in ("today", "week", "chores", "lists", "meals"):
            self.assertContains(self.panel(name), f'data-testid="panel-{name}"')

    def test_today_shows_dinner_chores_and_routines_now(self):
        recipe = Recipe.objects.create(account=self.account, title="Tacos")
        MealPlan.objects.create(account=self.account, date=self.today, recipe=recipe, meal_type="dinner")
        period = Routine.period_at(timezone.localtime())
        routine = Routine.objects.create(account=self.account, member=self.sam, title="Now routine", time_of_day=period)
        RoutineStep.objects.create(routine=routine, title="Brush teeth")
        other = next(key for key, _ in Routine.TIME_CHOICES if key != period)
        later = Routine.objects.create(account=self.account, member=self.sam, title="Other routine", time_of_day=other)
        RoutineStep.objects.create(routine=later, title="Pajamas")

        response = self.panel("today")
        self.assertContains(response, "Tacos")
        self.assertContains(response, "Feed dog")
        self.assertContains(response, "Now routine")
        self.assertNotContains(response, "Other routine")
        # The Chores tab has every routine for today.
        self.assertContains(self.panel("chores"), "Other routine")

    def test_week_and_today_show_calendar_events(self):
        from calendar_events.models import CalendarEvent  # noqa: PLC0415

        start = timezone.make_aware(datetime.datetime.combine(self.today + datetime.timedelta(days=3),
                                                              datetime.time(15, 0)))
        CalendarEvent.objects.create(account=self.account, title="Dentist", start=start,
                                     end=start + datetime.timedelta(hours=1))
        self.assertContains(self.panel("week"), "Dentist")
        self.assertNotContains(self.panel("today"), "Dentist")

    def test_meals_panel_shows_week_plan(self):
        recipe = Recipe.objects.create(account=self.account, title="Pancakes")
        MealPlan.objects.create(account=self.account, date=self.today + datetime.timedelta(days=2), recipe=recipe,
                                meal_type="breakfast")
        response = self.panel("meals")
        self.assertContains(response, "Pancakes")
        self.assertContains(response, "Breakfast")

    def test_lists_panel_switches_list(self):
        packing = ShoppingList.objects.create(account=self.account, name="Packing", kind=ShoppingList.KIND_CHECKLIST)
        ShoppingItem.objects.create(account=self.account, name="Milk")
        ShoppingItem.objects.create(account=self.account, name="Swimsuit", shopping_list=packing)
        default = self.panel("lists")
        self.assertContains(default, "Milk")
        self.assertNotContains(default, "Swimsuit")
        packed = self.panel("lists", list=packing.pk)
        self.assertContains(packed, "Swimsuit")
        self.assertNotContains(packed, "Milk")
        self.assertContains(self.panel("lists", list="junk"), "Milk")

    def test_panels_never_show_another_familys_data(self):
        _user, other = make_family("other")
        stranger = FamilyMember.objects.create(account=other, name="Stranger")
        chore = Chore.objects.create(account=other, title="Secret chore", start_date=self.today)
        chore.assignees.set([stranger])
        other_list = ShoppingList.objects.create(account=other, name="Their list")
        ShoppingItem.objects.create(account=other, name="Their item", shopping_list=other_list)
        self.assertNotContains(self.panel("chores"), "Secret chore")
        response = self.panel("lists", list=other_list.pk)
        self.assertNotContains(response, "Their item")
        self.assertNotContains(response, "Their list")


class TickTests(DisplayTestCase):
    def setUp(self):
        super().setUp()
        self.sam = FamilyMember.objects.create(account=self.account, name="Sam", is_kid=True)
        self.chore = Chore.objects.create(account=self.account, title="Feed dog", start_date=self.today, stars=2)
        self.chore.assignees.set([self.sam])
        self.pair_client()

    def tick_chore(self, chore=None, member=None, done="1"):
        return self.client.post(reverse("display:tick_chore", args=[(chore or self.chore).pk]),
                                {"member": (member or self.sam).pk, "done": done}, HTTP_HX_REQUEST="true")

    def test_tick_chore_earns_stars_and_untick_takes_them_back(self):
        response = self.tick_chore()
        self.assertContains(response, "All done!")
        completion = ChoreCompletion.objects.get(chore=self.chore, member=self.sam, date=self.today)
        self.assertIsNone(completion.completed_by)
        self.assertEqual(StarEntry.balance(self.sam), 2)

        self.tick_chore()  # ticking twice doesn't double-award
        self.assertEqual(StarEntry.balance(self.sam), 2)

        self.tick_chore(done="0")
        self.assertFalse(ChoreCompletion.objects.exists())
        self.assertEqual(StarEntry.balance(self.sam), 0)

    def test_cannot_tick_chore_not_due_today_or_not_assigned(self):
        later = Chore.objects.create(account=self.account, title="Later", start_date=self.today + datetime.timedelta(days=1),
                                     repeat=Chore.REPEAT_ONCE)
        later.assignees.set([self.sam])
        self.assertEqual(self.tick_chore(chore=later).status_code, 404)
        ava = FamilyMember.objects.create(account=self.account, name="Ava")
        self.assertEqual(self.tick_chore(member=ava).status_code, 404)
        self.assertFalse(ChoreCompletion.objects.exists())

    def test_cannot_tick_another_familys_chore(self):
        _user, other = make_family("other")
        stranger = FamilyMember.objects.create(account=other, name="Stranger")
        chore = Chore.objects.create(account=other, title="Theirs", start_date=self.today)
        chore.assignees.set([stranger])
        self.assertEqual(self.tick_chore(chore=chore, member=stranger).status_code, 404)
        self.assertEqual(self.tick_chore(member=stranger).status_code, 404)

    def test_tick_needs_post_and_device(self):
        url = reverse("display:tick_chore", args=[self.chore.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.cookies.clear()
        self.client.force_login(self.parent)  # a parent login isn't a device
        response = self.client.post(url, {"member": self.sam.pk, "done": "1"})
        self.assertRedirects(response, reverse("display:pair"), fetch_redirect_response=False)
        self.assertFalse(ChoreCompletion.objects.exists())

    def test_tick_routine_step(self):
        routine = Routine.objects.create(account=self.account, member=self.sam, title="Bedtime")
        step = RoutineStep.objects.create(routine=routine, title="Brush teeth")
        url = reverse("display:tick_step", args=[step.pk])
        response = self.client.post(url, {"done": "1"}, HTTP_HX_REQUEST="true")
        self.assertContains(response, "All done!")
        self.assertContains(response, "🎉🌟🎉")
        self.assertTrue(RoutineStepCompletion.objects.filter(step=step, date=self.today).exists())
        self.client.post(url, {"done": "0"}, HTTP_HX_REQUEST="true")
        self.assertFalse(RoutineStepCompletion.objects.exists())

    def test_cannot_tick_routine_not_due_today(self):
        codes = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        not_today = [c for i, c in enumerate(codes) if i != self.today.weekday()][:1]
        routine = Routine.objects.create(account=self.account, member=self.sam, title="Other day", weekdays=not_today)
        step = RoutineStep.objects.create(routine=routine, title="Step")
        response = self.client.post(reverse("display:tick_step", args=[step.pk]), {"done": "1"})
        self.assertEqual(response.status_code, 404)

    def test_tick_list_item(self):
        item = ShoppingItem.objects.create(account=self.account, name="Milk")
        url = reverse("display:tick_item", args=[item.pk])
        self.client.post(url, {"done": "1"}, HTTP_HX_REQUEST="true")
        item.refresh_from_db()
        self.assertTrue(item.checked)
        self.client.post(url, {"done": "0"}, HTTP_HX_REQUEST="true")
        item.refresh_from_db()
        self.assertFalse(item.checked)

    def test_cannot_tick_another_familys_item(self):
        _user, other = make_family("other")
        item = ShoppingItem.objects.create(account=other, name="Theirs")
        response = self.client.post(reverse("display:tick_item", args=[item.pk]), {"done": "1"})
        self.assertEqual(response.status_code, 404)
        item.refresh_from_db()
        self.assertFalse(item.checked)


class DevicesPageTests(DisplayTestCase):
    def test_parent_adds_display_and_sees_code(self):
        self.client.force_login(self.parent)
        response = self.client.post(reverse("display:devices"), {"name": "Hallway"}, follow=True)
        device = DisplayDevice.objects.get(account=self.account)
        self.assertEqual(device.name, "Hallway")
        self.assertEqual(device.created_by, self.parent)
        self.assertTrue(device.code_is_live)
        self.assertContains(response, device.pairing_code)
        self.assertContains(response, "/display/")

    def test_blank_name_gets_default(self):
        self.client.force_login(self.parent)
        self.client.post(reverse("display:devices"), {"name": "  "})
        self.assertEqual(DisplayDevice.objects.get().name, "Kitchen display")

    def test_device_limit(self):
        for i in range(MAX_DEVICES):
            DisplayDevice.objects.create(account=self.account, name=f"D{i}")
        self.client.force_login(self.parent)
        self.client.post(reverse("display:devices"), {"name": "One more"})
        self.assertEqual(DisplayDevice.objects.count(), MAX_DEVICES)

    def test_free_family_sent_to_upgrade(self):
        free_user, _free = make_family("freebie", tier=FamilyAccount.TIER_FREE)
        self.client.force_login(free_user)
        self.assertRedirects(self.client.get(reverse("display:devices")), reverse("core:upgrade_required"))
        self.client.post(reverse("display:devices"), {"name": "Nope"})
        self.assertFalse(DisplayDevice.objects.exists())

    def test_kid_cannot_manage_displays(self):
        kid = User.objects.create_user(username="kid", password="pw-12345!")
        FamilyMembership.objects.create(account=self.account, user=kid, role="student")
        self.client.force_login(kid)
        self.assertRedirects(self.client.get(reverse("display:devices")), reverse("school:my_agenda"),
                             fetch_redirect_response=False)
        self.client.post(reverse("display:devices"), {"name": "Kid's"})
        self.assertFalse(DisplayDevice.objects.exists())

    def test_list_is_scoped_to_family(self):
        _user, other = make_family("other")
        DisplayDevice.objects.create(account=other, name="Their screen")
        DisplayDevice.objects.create(account=self.account, name="Our screen")
        self.client.force_login(self.parent)
        response = self.client.get(reverse("display:devices"))
        self.assertContains(response, "Our screen")
        self.assertNotContains(response, "Their screen")

    def test_remove_signs_out_device(self):
        device = self.pair_client()
        tablet_cookie = self.client.cookies[COOKIE_NAME].value
        self.client.force_login(self.parent)
        self.client.post(reverse("display:device_revoke", args=[device.pk]))
        self.assertFalse(DisplayDevice.objects.exists())

        self.client.logout()
        self.client.cookies[COOKIE_NAME] = tablet_cookie
        self.assertRedirects(self.client.get(reverse("display:home")), reverse("display:pair"),
                             fetch_redirect_response=False)

    def test_cannot_touch_another_familys_device(self):
        _user, other = make_family("other")
        theirs = pending_device(other)
        self.client.force_login(self.parent)
        self.assertEqual(self.client.post(reverse("display:device_revoke", args=[theirs.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("display:device_new_code", args=[theirs.pk])).status_code, 404)
        self.assertTrue(DisplayDevice.objects.filter(pk=theirs.pk).exists())

    def test_new_code_for_expired_device(self):
        device = pending_device(self.account)
        device.pairing_expires_at = timezone.now() - datetime.timedelta(minutes=1)
        device.save()
        self.client.force_login(self.parent)
        self.client.post(reverse("display:device_new_code", args=[device.pk]))
        device.refresh_from_db()
        self.assertTrue(device.code_is_live)

    def test_profile_links_to_displays(self):
        self.client.force_login(self.parent)
        self.assertContains(self.client.get(reverse("core:profile")), reverse("display:devices"))

    def test_account_delete_removes_devices(self):
        pending_device(self.account)
        self.account.delete()
        self.assertFalse(DisplayDevice.objects.exists())


# ── #433 photo screensaver ────────────────────────────────────────────────

import io  # noqa: E402
import json  # noqa: E402
import zipfile  # noqa: E402
from unittest import mock  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from PIL import Image  # noqa: E402

from .models import Photo  # noqa: E402
from .photos import MAX_PHOTOS  # noqa: E402


def image_upload(name="beach.jpg", size=(3000, 2000), fmt="JPEG", exif=None, mode="RGB"):
    buf = io.BytesIO()
    img = Image.new(mode, size, (200, 120, 40, 255)[: len(mode)] if mode != "P" else 3)
    kwargs = {"exif": exif} if exif is not None else {}
    img.save(buf, fmt, **kwargs)
    return SimpleUploadedFile(name, buf.getvalue(), content_type=f"image/{fmt.lower()}")


def exif_with_gps_and_rotation():
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90° clockwise to view
    exif[0x010F] = "SpyCam"  # Make
    exif[0x8825] = {1: "N", 2: (35.0, 46.0, 0.0), 3: "W", 4: (78.0, 38.0, 0.0)}  # GPS IFD
    return exif


class PhotoTestCase(DisplayTestCase):
    def upload(self, *files, follow=False):
        return self.client.post(reverse("display:photos"), {"photos": list(files)}, follow=follow)

    def photo(self, account=None):
        from .photos import save_photo  # noqa: PLC0415

        return save_photo(account or self.account, image_upload(size=(800, 600)), None)


class PhotoUploadTests(PhotoTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.parent)

    def test_upload_resizes_rotates_and_strips_metadata(self):
        upload = image_upload(size=(3000, 2000), exif=exif_with_gps_and_rotation())
        response = self.upload(upload, follow=True)
        self.assertContains(response, "Added 1 photo.")
        photo = Photo.objects.get(account=self.account)
        self.assertEqual(photo.uploaded_by, self.parent)
        # Turned upright (portrait) and scaled to fit 1920.
        self.assertEqual((photo.width, photo.height), (1280, 1920))
        with photo.image.open("rb") as fh:
            stored = Image.open(io.BytesIO(fh.read()))
            self.assertEqual(stored.format, "JPEG")
            self.assertEqual(stored.size, (1280, 1920))
            exif = stored.getexif()
            self.assertNotIn(0x8825, exif)  # no GPS
            self.assertNotIn(0x010F, exif)  # no camera make
            self.assertNotIn(0x0112, exif)  # already upright
        with photo.thumbnail.open("rb") as fh:
            self.assertEqual(max(Image.open(fh).size), 480)
        # Not under MEDIA_ROOT, and no public URL.
        from django.conf import settings  # noqa: PLC0415

        self.assertFalse(photo.image.path.startswith(str(settings.MEDIA_ROOT)))

    def test_png_with_transparency_and_several_at_once(self):
        response = self.upload(image_upload("a.png", (300, 200), "PNG", mode="RGBA"),
                               image_upload("b.webp", (300, 200), "WEBP"),
                               image_upload("c.gif", (300, 200), "GIF", mode="P"), follow=True)
        self.assertContains(response, "Added 3 photos.")
        self.assertEqual(Photo.objects.count(), 3)

    def test_not_an_image_is_refused_but_others_still_added(self):
        junk = SimpleUploadedFile("notes.txt", b"definitely not a photo", content_type="image/jpeg")
        response = self.upload(junk, image_upload(size=(400, 300)), follow=True)
        self.assertContains(response, "Added 1 photo.")
        self.assertContains(response, "notes.txt isn")
        self.assertEqual(Photo.objects.count(), 1)

    def test_too_big_file_is_refused(self):
        from .photos import PhotoError, process  # noqa: PLC0415

        upload = image_upload(size=(400, 300))
        upload.size = 16 * 1024 * 1024
        with self.assertRaisesMessage(PhotoError, "is over 15 MB"):
            process(upload)

    def test_pixel_bomb_is_refused(self):
        from .photos import PhotoError, process  # noqa: PLC0415

        with mock.patch("display.photos.MAX_PIXELS", 1000), self.assertRaises(PhotoError):
            process(image_upload(size=(100, 100)))

    def test_photo_limit(self):
        with mock.patch("display.views.MAX_PHOTOS", 2):
            response = self.upload(*[image_upload(f"{i}.jpg", (200, 150)) for i in range(3)], follow=True)
        self.assertEqual(Photo.objects.count(), 2)
        self.assertContains(response, "up to 2 photos")
        self.assertEqual(MAX_PHOTOS, 200)

    def test_page_lists_only_this_familys_photos(self):
        mine = self.photo()
        _user, other = make_family("other")
        theirs = self.photo(other)
        response = self.client.get(reverse("display:photos"))
        self.assertContains(response, reverse("display:photo_file", args=[mine.pk, "thumb"]))
        self.assertNotContains(response, reverse("display:photo_file", args=[theirs.pk, "thumb"]))

    def test_delete_removes_row_and_files(self):
        photo = self.photo()
        storage, names = photo.image.storage, [photo.image.name, photo.thumbnail.name]
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("display:photo_delete", args=[photo.pk]))
        self.assertFalse(Photo.objects.exists())
        for name in names:
            self.assertFalse(storage.exists(name))

    def test_cannot_delete_another_familys_photo(self):
        _user, other = make_family("other")
        theirs = self.photo(other)
        self.assertEqual(self.client.post(reverse("display:photo_delete", args=[theirs.pk])).status_code, 404)
        self.assertTrue(Photo.objects.filter(pk=theirs.pk).exists())

    def test_account_delete_removes_photo_files(self):
        photo = self.photo()
        storage, name = photo.image.storage, photo.image.name
        with self.captureOnCommitCallbacks(execute=True):
            self.account.delete()
        self.assertFalse(storage.exists(name))

    def test_free_family_and_kids_cannot_manage_photos(self):
        free_user, _free = make_family("freebie", tier=FamilyAccount.TIER_FREE)
        self.client.force_login(free_user)
        self.assertRedirects(self.client.get(reverse("display:photos")), reverse("core:upgrade_required"))
        kid = User.objects.create_user(username="kid", password="pw-12345!")
        FamilyMembership.objects.create(account=self.account, user=kid, role="student")
        self.client.force_login(kid)
        self.assertRedirects(self.client.get(reverse("display:photos")), reverse("school:my_agenda"),
                             fetch_redirect_response=False)
        self.upload(image_upload())
        self.assertFalse(Photo.objects.exists())

    def test_export_includes_photos(self):
        photo = self.photo()
        from core.data_export import build_export_zip  # noqa: PLC0415

        with zipfile.ZipFile(io.BytesIO(build_export_zip(self.account))) as zf:
            with photo.image.open("rb") as fh:
                self.assertEqual(zf.read(f"photos/{photo.pk}.jpg"), fh.read())


class PhotoAccessTests(PhotoTestCase):
    def file_url(self, photo, size="full"):
        return reverse("display:photo_file", args=[photo.pk, size])

    def test_paired_display_gets_photo_and_playlist(self):
        photo = self.photo()
        self.pair_client()
        response = self.client.get(self.file_url(photo))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertIn("private", response["Cache-Control"])
        self.assertEqual(b"".join(response.streaming_content)[:2], b"\xff\xd8")
        playlist = self.client.get(reverse("display:photos_json")).json()
        self.assertEqual(playlist["photos"], [self.file_url(photo)])

    def test_parent_gets_thumbnail(self):
        photo = self.photo()
        self.client.force_login(self.parent)
        self.assertEqual(self.client.get(self.file_url(photo, "thumb")).status_code, 200)

    def test_nobody_else_gets_photos(self):
        photo = self.photo()
        url = self.file_url(photo)
        self.assertEqual(self.client.get(url).status_code, 404)  # anonymous
        self.assertEqual(self.client.get(reverse("display:photo_file", args=[photo.pk, "raw"])).status_code, 404)

        kid = User.objects.create_user(username="kid", password="pw-12345!")
        FamilyMembership.objects.create(account=self.account, user=kid, role="student")
        self.client.force_login(kid)
        self.assertEqual(self.client.get(url).status_code, 404)

        other_user, other = make_family("other")
        self.client.force_login(other_user)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.logout()
        self.pair_client(other)  # another family's display
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(reverse("display:photos_json")).json()["photos"], [])

    def test_removed_or_paused_display_gets_no_photos(self):
        photo = self.photo()
        device = self.pair_client()
        self.account.tier = FamilyAccount.TIER_FREE
        self.account.save()
        self.assertEqual(self.client.get(self.file_url(photo)).status_code, 404)
        self.account.tier = FamilyAccount.TIER_FAMILY
        self.account.save()
        device.delete()
        self.assertEqual(self.client.get(self.file_url(photo)).status_code, 404)
        self.assertRedirects(self.client.get(reverse("display:photos_json")), reverse("display:pair"),
                             fetch_redirect_response=False)


class ScreensaverSettingsTests(PhotoTestCase):
    def test_home_and_panels_carry_config(self):
        device = self.pair_client()
        self.photo()
        device.sleep_start, device.sleep_end = datetime.time(21, 30), datetime.time(6, 30)
        device.save()
        home = self.client.get(reverse("display:home"))
        self.assertContains(home, 'id="display-config"')
        self.assertEqual(home.context["display_config"]["sleepStart"], "21:30")
        panel = self.client.get(reverse("display:panel", args=["week"]))
        config = json.loads(panel["HX-Trigger"])["displayConfig"]
        self.assertEqual(config, {"screensaverMinutes": 5, "sleepStart": "21:30", "sleepEnd": "06:30",
                                  "photoCount": 1, "photosUrl": reverse("display:photos_json")})

    def test_parent_saves_settings(self):
        device = pending_device(self.account)
        self.client.force_login(self.parent)
        url = reverse("display:device_settings", args=[device.pk])
        self.client.post(url, {"screensaver_minutes": "10", "sleep_on": "1", "sleep_start": "22:00",
                               "sleep_end": "06:00"})
        device.refresh_from_db()
        self.assertEqual(device.screensaver_minutes, 10)
        self.assertEqual((device.sleep_start, device.sleep_end), (datetime.time(22), datetime.time(6)))

        self.client.post(url, {"screensaver_minutes": "0"})
        device.refresh_from_db()
        self.assertEqual(device.screensaver_minutes, 0)
        self.assertIsNone(device.sleep_start)

    def test_bad_settings_are_ignored(self):
        device = pending_device(self.account)
        self.client.force_login(self.parent)
        url = reverse("display:device_settings", args=[device.pk])
        self.client.post(url, {"screensaver_minutes": "7"})
        self.client.post(url, {"screensaver_minutes": "x"})
        response = self.client.post(url, {"screensaver_minutes": "5", "sleep_on": "1", "sleep_start": "22:00",
                                          "sleep_end": "22:00"}, follow=True)
        self.assertContains(response, "Pick when the screen should go dark")
        device.refresh_from_db()
        self.assertEqual(device.screensaver_minutes, 5)
        self.assertIsNone(device.sleep_start)

    def test_cannot_change_another_familys_display(self):
        _user, other = make_family("other")
        theirs = pending_device(other)
        self.client.force_login(self.parent)
        response = self.client.post(reverse("display:device_settings", args=[theirs.pk]), {"screensaver_minutes": "0"})
        self.assertEqual(response.status_code, 404)
        theirs.refresh_from_db()
        self.assertEqual(theirs.screensaver_minutes, 5)
