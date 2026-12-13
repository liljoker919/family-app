import csv
import io
import zipfile

from chores.models import (Chore, ChoreCompletion, Redemption, Reward, Routine, RoutineStep,
                           RoutineStepCompletion, StarEntry)
from cookbook.models import Ingredient, Recipe, RecipeStep
from property.models import MaintenanceProject, Property
from shopping.models import ShoppingItem, ShoppingList
from tasks.models import FamilyTask, TaskComment
from vacations.models import ItineraryItem, Reservation, Vacation, VacationExpense
from vehicles.models import Vehicle, VehicleService

from .models import FamilyMember


def _csv_bytes(fields, objects):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(fields)
    for obj in objects:
        writer.writerow([getattr(obj, field) for field in fields])
    return buf.getvalue().encode("utf-8")


def build_export_zip(account):
    """Right to data portability (#319): a ZIP of one CSV per account-scoped
    model, built synchronously in-request. Household data volumes here are
    small enough that a background job + S3 upload would be infrastructure
    the app doesn't otherwise need."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "family_members.csv",
            _csv_bytes(
                ["id", "name", "color", "emoji", "is_kid", "user_id", "sort_order", "created_at"],
                FamilyMember.objects.filter(account=account),
            ),
        )
        zf.writestr(
            "vehicles.csv",
            _csv_bytes(
                ["id", "year", "make", "model", "vin", "color", "license_plate", "current_mileage", "registration_expiry"],
                Vehicle.objects.filter(account=account),
            ),
        )
        zf.writestr(
            "vehicle_services.csv",
            _csv_bytes(
                ["id", "vehicle_id", "service_type", "description", "date", "mileage_at_service", "cost", "provider"],
                VehicleService.objects.filter(vehicle__account=account),
            ),
        )
        zf.writestr(
            "properties.csv",
            _csv_bytes(
                ["id", "name", "address", "property_type"],
                Property.objects.filter(account=account),
            ),
        )
        zf.writestr(
            "maintenance_projects.csv",
            _csv_bytes(
                [
                    "id", "prop_id", "title", "description", "category", "status", "priority",
                    "estimated_cost", "actual_cost", "due_date", "completion_date",
                    "contractor_name", "contractor_phone", "contractor_notes",
                ],
                MaintenanceProject.objects.filter(prop__account=account),
            ),
        )
        zf.writestr(
            "vacations.csv",
            _csv_bytes(
                ["id", "name", "destination", "start_date", "end_date", "notes", "status"],
                Vacation.objects.filter(account=account),
            ),
        )
        zf.writestr(
            "vacation_expenses.csv",
            _csv_bytes(
                ["id", "vacation_id", "date", "category", "description", "amount", "paid_by"],
                VacationExpense.objects.filter(vacation__account=account),
            ),
        )
        zf.writestr(
            "reservations.csv",
            _csv_bytes(
                [
                    "id", "vacation_id", "type", "provider", "confirmation_number", "departure_time", "arrival_time", "notes",
                    # Type-specific extras, appended so existing columns keep their positions.
                    "flight_number", "departure_airport", "arrival_airport",
                    "property_name", "address", "room_type", "host_name", "host_phone", "listing_url",
                    "pickup_location", "dropoff_location", "vehicle_class",
                ],
                Reservation.objects.filter(vacation__account=account),
            ),
        )
        zf.writestr(
            "itinerary_items.csv",
            _csv_bytes(
                ["id", "vacation_id", "date", "time", "title", "description", "location"],
                ItineraryItem.objects.filter(vacation__account=account),
            ),
        )
        zf.writestr(
            "tasks.csv",
            _csv_bytes(
                [
                    "id", "title", "description", "status", "priority", "assigned_to_id", "assigned_member_id",
                    "due_date", "recurrence", "recurrence_interval", "recurrence_until", "previous_id",
                    "maintenance_project_id", "created_at",
                ],
                FamilyTask.objects.filter(account=account),
            ),
        )
        zf.writestr(
            "task_comments.csv",
            _csv_bytes(
                ["id", "task_id", "author_id", "body", "created_at"],
                TaskComment.objects.filter(task__account=account),
            ),
        )
        zf.writestr(
            "recipes.csv",
            _csv_bytes(
                [
                    "id", "title", "description", "category", "prep_time_minutes", "cook_time_minutes",
                    "servings", "is_family_favorite", "source", "created_at",
                ],
                Recipe.objects.filter(account=account),
            ),
        )
        zf.writestr(
            "ingredients.csv",
            _csv_bytes(
                ["id", "recipe_id", "name", "quantity", "unit"],
                Ingredient.objects.filter(recipe__account=account),
            ),
        )
        zf.writestr(
            "recipe_steps.csv",
            _csv_bytes(
                ["id", "recipe_id", "step_number", "instruction"],
                RecipeStep.objects.filter(recipe__account=account),
            ),
        )
        zf.writestr(
            "shopping_items.csv",
            _csv_bytes(
                ["id", "shopping_list_id", "name", "quantity", "unit", "category", "checked", "source_recipe_id", "added_at"],
                ShoppingItem.objects.filter(account=account),
            ),
        )
        zf.writestr(
            "shopping_lists.csv",
            _csv_bytes(
                ["id", "name", "kind", "emoji", "color", "sort_order", "created_at"],
                ShoppingList.objects.filter(account=account),
            ),
        )
        # #428 — assignee names flattened into one column.
        chores = Chore.objects.filter(account=account).prefetch_related("assignees")
        for chore in chores:
            chore.assignee_names = "; ".join(m.name for m in chore.assignees.all())
        zf.writestr(
            "chores.csv",
            _csv_bytes(
                ["id", "title", "emoji", "stars", "assignee_names", "repeat", "weekdays", "start_date", "end_date",
                 "is_active", "created_at"],
                chores,
            ),
        )
        zf.writestr(
            "chore_completions.csv",
            _csv_bytes(
                ["id", "chore_id", "member_id", "date", "completed_at", "completed_by_id"],
                ChoreCompletion.objects.filter(chore__account=account),
            ),
        )
        # #430 — stars & rewards
        zf.writestr("rewards.csv", _csv_bytes(
            ["id", "title", "emoji", "cost", "is_active", "created_at"], Reward.objects.filter(account=account)))
        zf.writestr("reward_requests.csv", _csv_bytes(
            ["id", "member_id", "title", "cost", "status", "requested_at", "decided_at"],
            Redemption.objects.filter(account=account)))
        zf.writestr("stars.csv", _csv_bytes(
            ["id", "member_id", "amount", "kind", "note", "created_at"], StarEntry.objects.filter(account=account)))
        # #429 — routines
        zf.writestr("routines.csv", _csv_bytes(
            ["id", "member_id", "title", "emoji", "time_of_day", "weekdays", "celebrate", "is_active", "created_at"],
            Routine.objects.filter(account=account)))
        zf.writestr("routine_steps.csv", _csv_bytes(
            ["id", "routine_id", "title", "emoji", "sort_order"], RoutineStep.objects.filter(routine__account=account)))
        zf.writestr("routine_step_completions.csv", _csv_bytes(
            ["id", "step_id", "date", "completed_at", "completed_by_id"],
            RoutineStepCompletion.objects.filter(step__routine__account=account)))
        # #433 — the wall display's photos, as the JPEGs we store (already
        # compressed, so stored rather than deflated again).
        from display.models import Photo  # noqa: PLC0415

        for photo in Photo.objects.filter(account=account).order_by("id"):
            with photo.image.open("rb") as fh:
                info = zipfile.ZipInfo(f"photos/{photo.pk}.jpg", date_time=photo.uploaded_at.timetuple()[:6])
                zf.writestr(info, fh.read(), compress_type=zipfile.ZIP_STORED)

    return buf.getvalue()
