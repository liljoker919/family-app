"""One-off (and safe to repeat) clean-up of change history for records that
no longer exist: deleted on their own, with their parent, or with their whole
family account, before core.history started removing history on delete.

    manage.py purge_orphaned_history --dry-run   # counts per model, changes nothing
    manage.py purge_orphaned_history             # deletes them
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from core.history import history_models, keeps_history_on_delete, orphaned_history


class Command(BaseCommand):
    help = "Delete historical rows whose record (or its parent or family account) no longer exists."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Print counts per model; delete nothing.")

    def handle(self, *args, dry_run=False, **options):
        total = 0
        with transaction.atomic():
            for model, history in sorted(history_models(), key=lambda pair: pair[0]._meta.label):
                label = model._meta.label
                if keeps_history_on_delete(model):
                    self.stdout.write(f"{label}: skipped (keep_history_on_delete)")
                    continue
                rows = orphaned_history(model, history)
                count = rows.count()
                total += count
                if count and not dry_run:
                    rows.delete()
                self.stdout.write(f"{label}: {count} orphaned historical row(s)")
        verb = "would delete" if dry_run else "deleted"
        self.stdout.write(self.style.SUCCESS(f"Total: {verb} {total} row(s){' (dry run)' if dry_run else ''}."))
