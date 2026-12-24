"""
deploy/backup_freshness.py

Checks that last night's production Postgres backup reached S3 and looks sane
(#489, the shared backup standard; copied from sports_analytics #1086). It runs
daily from GitHub Actions (.github/workflows/backup-freshness.yml), not from the
server, so a server that's down still raises the alert.

    aws s3api list-objects-v2 --bucket <bucket> --prefix family-app-db/ --output json > listing.json
    python deploy/backup_freshness.py listing.json

Exits 1 with the reason when the newest pg-*.sql.gz is missing, older than
MAX_AGE_HOURS, or smaller than a floor taken from recent dumps. Needs only
s3:ListBucket on the prefix: it never reads or writes a backup.
"""
from __future__ import annotations

import json
import statistics
import sys
from datetime import datetime, timedelta, timezone

MAX_AGE_HOURS = 26          # the backup runs at 03:00 UTC; a day plus slack
MIN_BYTES = 50_000          # real dumps are ~180 KB (Dec 2026); an empty schema dump is far smaller
RECENT = 7                  # dumps the size floor is taken from
SHRINK_LIMIT = 0.5          # newest below half the recent median: suspect


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def check(listing: dict, now: datetime) -> tuple[bool, str]:
    """(ok, message) for an ``aws s3api list-objects-v2`` JSON listing."""
    dumps = sorted(
        (o for o in listing.get("Contents") or []
         if o["Key"].rsplit("/", 1)[-1].startswith("pg-") and o["Key"].endswith(".sql.gz")),
        key=lambda o: _parse_time(o["LastModified"]),
    )
    if not dumps:
        return False, "No pg-*.sql.gz backups found under the prefix."

    newest = dumps[-1]
    age = now - _parse_time(newest["LastModified"])
    size = int(newest["Size"])
    earlier = [int(o["Size"]) for o in dumps[-1 - RECENT:-1]]
    floor = max(MIN_BYTES, int(statistics.median(earlier) * SHRINK_LIMIT)) if earlier else MIN_BYTES
    summary = f"newest {newest['Key']} ({size:,} bytes, {age.total_seconds() / 3600:.1f} h old)"

    if age > timedelta(hours=MAX_AGE_HOURS):
        return False, f"Backup is stale: {summary}; expected one within {MAX_AGE_HOURS} h."
    if size < floor:
        return False, f"Backup looks truncated: {summary}; floor {floor:,} bytes from the last {len(earlier)} dump(s)."
    return True, f"Backup OK: {summary}."


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    with open(args[0], encoding="utf-8") as fh:
        text = fh.read().strip()
    listing = json.loads(text) if text else {}      # an empty prefix lists as nothing
    ok, message = check(listing, datetime.now(timezone.utc))
    print(message if ok else f"::error::{message}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
