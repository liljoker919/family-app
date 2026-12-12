"""Change history (django-simple-history) must not outlive the data it copies:
the Privacy Policy promises deleted means deleted (core/history.py)."""

import datetime
import io
from decimal import Decimal

from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db.models.signals import post_delete
from django.test import TestCase
from django.utils import timezone

from cookbook.models import Recipe
from property.models import MaintenanceProject, Property
from school.models import Assignment, Course, Student
from tasks.models import FamilyTask
from vacations.models import ItineraryItem, Reservation, Vacation, VacationExpense
from vehicles.models import Vehicle, VehicleService

from .history import account_link, history_models, purge_account_history, purge_instance_history
from .models import FamilyAccount, FamilyMembership

User = get_user_model()
TODAY = datetime.date(2026, 12, 12)


def history_count(model, **filters):
    return model.history.model.objects.filter(**filters).count()


def total_history():
    return sum(history.objects.count() for _model, history in history_models())


def make_family(tag):
    owner = User.objects.create_user(username=f"hist_{tag}", password="pass-12345")
    account = FamilyAccount.objects.create(name=f"Hist {tag}", slug=f"hist-{tag}", owner=owner,
                                           tier=FamilyAccount.TIER_FAMILY, onboarding_complete=True)
    FamilyMembership.objects.create(account=account, user=owner, role="owner")
    vehicle = Vehicle.objects.create(account=account, year=2019, make="Ford", model="F-150", vin=f"VIN{tag}",
                                     color="Black", license_plate=f"P{tag}", current_mileage=1000,
                                     registration_expiry=TODAY)
    VehicleService.objects.create(vehicle=vehicle, service_type="OIL", date=TODAY, mileage_at_service=900)
    prop = Property.objects.create(account=account, name="Home", address="1 Main St")
    MaintenanceProject.objects.create(prop=prop, title="Gutters")
    trip = Vacation.objects.create(account=account, name="Trip", destination="Beach", start_date=TODAY,
                                   end_date=TODAY)
    VacationExpense.objects.create(vacation=trip, date=TODAY, category="FOOD", description="Lunch",
                                   amount=Decimal("10.00"), paid_by="Mom")
    now = timezone.now()
    Reservation.objects.create(vacation=trip, type="HOTEL", provider="Hilton", confirmation_number="H1",
                               departure_time=now, arrival_time=now)
    ItineraryItem.objects.create(vacation=trip, date=TODAY, title="Pier")
    Recipe.objects.create(account=account, title="Tacos")
    FamilyTask.objects.create(account=account, title="Taxes")
    student = Student.objects.create(account=account, name="Maya")
    course = Course.objects.create(account=account, student=student, name="Math")
    assignment = Assignment.objects.create(account=account, course=course, student=student, title="Worksheet",
                                           due_date=TODAY)
    # A change, so there's more than the "+" row.
    assignment.title = "Worksheet 2"
    assignment.save()
    return owner, account, trip


class HistoryCoverageTest(TestCase):
    """Fails when a model gains HistoricalRecords that core/history.py can't handle."""

    def test_every_history_model_reaches_a_family_account(self):
        models = [model for model, _history in history_models()]
        self.assertGreaterEqual(len(models), 13)
        unreachable = [m._meta.label for m in models if account_link(m) is None]
        self.assertEqual(unreachable, [], "Give these a path to FamilyAccount or handle them in core/history.py")

    def test_every_history_model_purges_on_delete(self):
        missing = [m._meta.label for m, _h in history_models()
                   if purge_instance_history not in post_delete._live_receivers(m)[0]]
        self.assertEqual(missing, [])

    def test_make_family_covers_every_history_model(self):
        """The account-deletion test below only proves what it creates; keep it in
        step with the registered history models."""
        _owner, account, _trip = make_family("cov")
        empty = [m._meta.label for m, history in history_models() if not history.objects.exists()]
        self.assertEqual(empty, [], "Add these models to make_family() in core/tests_history.py")


class AccountDeletionHistoryTest(TestCase):
    def test_deleting_account_leaves_no_history_for_it(self):
        make_family("kept")
        other_rows = {h._meta.label: h.objects.count() for _m, h in history_models()}
        owner, account, trip = make_family("gone")

        # History left behind the old way, before history was purged on delete:
        # a reservation deleted with the receiver off, so its rows can only be
        # traced back to the account through the trip.
        stale = Reservation.objects.create(vacation=trip, type="CAR", provider="Hertz", confirmation_number="C9",
                                           departure_time=timezone.now(), arrival_time=timezone.now())
        stale_pk = stale.pk  # delete() clears .pk
        uid = "purge_history_vacations.reservation"
        post_delete.disconnect(purge_instance_history, sender=Reservation, dispatch_uid=uid)
        try:
            stale.delete()
        finally:
            post_delete.connect(purge_instance_history, sender=Reservation, dispatch_uid=uid)
        self.assertEqual(history_count(Reservation, id=stale_pk), 2)

        self.client.force_login(owner)
        with mock.patch("core.views._cancel_active_subscriptions"):
            self.client.post("/profile/delete/", {"password": "pass-12345"})
        self.assertFalse(FamilyAccount.objects.filter(slug="hist-gone").exists())

        # Only the other family's history is left, untouched.
        self.assertEqual({h._meta.label: h.objects.count() for _m, h in history_models()}, other_rows)

    def test_purge_account_history_helper(self):
        _owner, account, _trip = make_family("helper")
        counts = purge_account_history(account)
        self.assertEqual(set(counts), {m._meta.label for m, _h in history_models()})
        self.assertTrue(all(n > 0 for n in counts.values()), counts)
        self.assertEqual(total_history(), 0)


class RecordDeletionHistoryTest(TestCase):
    def test_deleting_an_assignment_removes_its_history(self):
        _owner, account, _trip = make_family("rec")
        assignment = Assignment.objects.get(account=account)
        pk = assignment.pk  # delete() clears .pk
        self.assertEqual(history_count(Assignment, id=pk), 2)
        assignment.delete()
        self.assertEqual(history_count(Assignment, id=pk), 0)
        self.assertGreater(history_count(Course), 0)  # other records keep theirs

    def test_cascade_takes_children_history_too(self):
        _owner, account, trip = make_family("cascade")
        trip.delete()
        for model in (Vacation, VacationExpense, Reservation, ItineraryItem):
            self.assertEqual(history_count(model), 0, model._meta.label)
        self.assertGreater(history_count(Vehicle), 0)

    def test_history_still_recorded_for_live_records(self):
        _owner, account, _trip = make_family("live")
        task = FamilyTask.objects.get(account=account)
        task.title = "Taxes 2026"
        task.save()
        self.assertEqual(list(task.history.values_list("history_type", flat=True)), ["~", "+"])


class PurgeOrphanedHistoryCommandTest(TestCase):
    def _orphan_a_task(self, account):
        task = FamilyTask.objects.get(account=account)
        pk = task.pk  # delete() clears .pk
        post_delete.disconnect(purge_instance_history, sender=FamilyTask,
                               dispatch_uid="purge_history_tasks.familytask")
        try:
            task.delete()
        finally:
            post_delete.connect(purge_instance_history, sender=FamilyTask,
                                dispatch_uid="purge_history_tasks.familytask")
        self.assertEqual(history_count(FamilyTask, id=pk), 2)  # "+" and "-"
        return pk

    def run_command(self, *args):
        out = io.StringIO()
        call_command("purge_orphaned_history", *args, stdout=out)
        return out.getvalue()

    def test_dry_run_changes_nothing_and_reports_counts(self):
        _owner, account, _trip = make_family("dry")
        self._orphan_a_task(account)
        before = {h._meta.label: h.objects.count() for _m, h in history_models()}
        output = self.run_command("--dry-run")
        self.assertEqual({h._meta.label: h.objects.count() for _m, h in history_models()}, before)
        self.assertIn("tasks.FamilyTask: 2 orphaned historical row(s)", output)
        self.assertIn("school.Assignment: 0 orphaned historical row(s)", output)
        self.assertIn("Total: would delete 2 row(s) (dry run).", output)

    def test_real_run_deletes_only_orphans(self):
        _owner, account, _trip = make_family("real")
        task_pk = self._orphan_a_task(account)
        assignments_before = history_count(Assignment)
        output = self.run_command()
        self.assertEqual(history_count(FamilyTask, id=task_pk), 0)
        self.assertEqual(history_count(Assignment), assignments_before)
        self.assertIn("Total: deleted 2 row(s).", output)
