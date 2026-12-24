"""The nightly backup freshness check (#489). Plain unittest: no database needed."""
import os
import tempfile
import unittest
from datetime import datetime, timezone

from deploy.backup_freshness import check, main

NOW = datetime(2026, 12, 24, 5, 0, tzinfo=timezone.utc)
KB = 1_000


def _obj(day, size, hour=3, key=None):
    return {"Key": key or f"family-app-db/pg-202612{day:02d}-0300{hour:02d}.sql.gz",
            "LastModified": f"2026-12-{day:02d}T{hour:02d}:00:05.000Z", "Size": size}


class BackupFreshnessTests(unittest.TestCase):
    def test_fresh_backup_of_normal_size_passes(self):
        ok, msg = check({"Contents": [_obj(d, 180 * KB) for d in range(16, 25)]}, NOW)
        self.assertTrue(ok, msg)

    def test_stale_backup_fails(self):
        ok, msg = check({"Contents": [_obj(d, 180 * KB) for d in range(14, 23)]}, NOW)   # newest Dec 22
        self.assertFalse(ok)
        self.assertIn("stale", msg)

    def test_truncated_backup_fails(self):
        listing = {"Contents": [_obj(d, 180 * KB) for d in range(16, 24)] + [_obj(24, 60 * KB)]}
        ok, msg = check(listing, NOW)
        self.assertFalse(ok)
        self.assertIn("truncated", msg)

    def test_tiny_first_backup_fails_the_absolute_floor(self):
        ok, msg = check({"Contents": [_obj(24, 2 * KB)]}, NOW)
        self.assertFalse(ok)
        self.assertIn("truncated", msg)

    def test_no_backups_and_other_files_are_ignored(self):
        self.assertFalse(check({}, NOW)[0])
        ok, msg = check({"Contents": [_obj(24, 180 * KB, key="family-app-db/notes.txt")]}, NOW)
        self.assertFalse(ok)
        self.assertIn("No pg-", msg)

    def test_cli_fails_on_an_empty_listing(self):
        # An empty prefix makes `aws s3api list-objects-v2` print nothing at all.
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        try:
            self.assertEqual(main([path]), 1)
        finally:
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
