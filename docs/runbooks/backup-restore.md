# Runbook: backup and restore

Where backups go, how to check they're actually happening, and how to restore and verify one.

## Where backups go

Nightly at 03:00 UTC (10 p.m. Eastern), on the Lightsail box, via cron
(`/etc/cron.d/family-app-backup`, installed by `deploy/setup.sh` from `deploy/family-app-backup.cron`):

- `deploy/backup-db-postgres.sh` runs `pg_dump` inside the `postgres` container and writes
  `pg-<timestamp>.sql.gz` to `/srv/family-app/backups/`. If `pg_dump` fails, or the dump lacks
  pg_dump's closing "dump complete" line, it deletes the file and exits 1, so the log and the
  freshness alert both show the failure.
- It keeps 30 days locally and uploads each dump to `s3://$BACKUP_S3_BUCKET/family-app-db/`
  (`BACKUP_S3_BUCKET` in `/etc/family-app/env`). If that variable is missing it logs a WARNING
  and the dump exists only on the server.
- S3 keeps dumps for 30 days: the bucket's lifecycle rule `expire-family-app-db-30d` (prefix
  `family-app-db/`) deletes older ones (`docs/deploy/data-retention.md`).

The SQLite-era `backup-db.sh` was removed in #489.

## Check backups are actually happening

```bash
ssh ec2-user@<LIGHTSAIL_IP>
ls -lt /srv/family-app/backups/ | head
sudo tail -50 /var/log/family-app/backup.log
```

The newest file's timestamp should be within the last ~24h. See the backup-freshness alert
(below) for the automated version of this check.

## Restore a backup

1. Pick the backup to restore from `/srv/family-app/backups/` (newest, unless rolling back to
   before a specific bad change).
2. Stop the app so nothing writes to the database mid-restore:

   ```bash
   sudo systemctl stop family-app
   ```

3. Restore it:

   ```bash
   cd /srv/family-app
   gunzip -c backups/pg-<timestamp>.sql.gz | \
     docker compose -f deploy/docker-compose.yml exec -T postgres psql -U "$DB_USER" "$DB_NAME"
   ```

   If the server's local copies are gone (a new instance), download one from S3 first:

   ```bash
   aws s3 ls "s3://$BACKUP_S3_BUCKET/family-app-db/" | tail -3
   aws s3 cp "s3://$BACKUP_S3_BUCKET/family-app-db/pg-<timestamp>.sql.gz" backups/
   ```

4. Restart the app and confirm it's serving the restored data:

   ```bash
   sudo systemctl start family-app
   curl -I https://heyfamlyapp.com/
   ```

## Verify a restore

Don't consider a restore done until you've confirmed the data is actually there:

- Sign in as a known account that existed in the backup and check its data (calendar events,
  tasks, etc.) matches what's expected for that point in time.
- `python manage.py check --settings=family_project.settings.prod` for an obvious schema
  mismatch between the restored data and the currently-deployed code.
- If the restore is older than the latest deployed migrations, run `migrate` before restarting
  the app — see `docs/deploy/migrations.md`.

## Restore drill (rehearsal, no downtime)

Run this once to prove a backup restores, and again after any change to the backup script.
It loads a dump into a throwaway Postgres container and compares row counts with production.
Nothing touches the live database. As `ec2-user` on the server:

```bash
cd /srv/family-app
set -a; source <(sudo cat /etc/family-app/env); set +a

# 1. The newest dump, from S3 (proves the off-server copy, not just the local one)
latest=$(aws s3 ls "s3://$BACKUP_S3_BUCKET/family-app-db/" | sort | tail -1 | awk '{print $4}')
aws s3 cp "s3://$BACKUP_S3_BUCKET/family-app-db/$latest" /tmp/

# 2. A scratch Postgres 16, loaded with the dump
docker run -d --name restore-drill -e POSTGRES_PASSWORD=drill postgres:16
sleep 10
docker exec restore-drill createuser -U postgres "$DB_USER"
gunzip -c "/tmp/$latest" | docker exec -i restore-drill psql -q -U postgres -d postgres

# 3. Row counts: restored copy, then production
q="select (select count(*) from auth_user) as users, (select count(*) from calendar_events_calendarevent) as events, (select count(*) from django_migrations) as migrations;"
docker exec restore-drill psql -U postgres -d postgres -c "$q"
docker compose -f deploy/docker-compose.yml exec -T postgres psql -U "$DB_USER" "$DB_NAME" -c "$q"

# 4. Clean up
docker rm -f restore-drill && rm "/tmp/$latest"
```

The counts should match, or production should be slightly higher (rows added since the dump).
Record each drill. Production had no calendar events at the first drill, so also compare a table with rows (for example tasks) next time.

| Date | Dump | users (restored / prod) | events (restored / prod) | migrations (restored / prod) | Time to restore |
| --- | --- | --- | --- | --- | --- |
| 2026-12-24 | `pg-20261224-030002.sql.gz` (from S3) | 13 / 13 | 0 / 0 | 99 / 99 | about 2 min |

## Backup-freshness alert

`.github/workflows/backup-freshness.yml` runs daily at 05:00 UTC, two hours after the backup.
It lists `family-app-db/` in S3 and fails when the newest `pg-*.sql.gz` is missing, more than
26 hours old, or under half the median size of the 7 before it (`deploy/backup_freshness.py`,
tested in `deploy/test_backup_freshness.py`). It runs on GitHub, not the server, so it still
alerts when the server is down.

`nightly-report.yml` logs each scheduled run on the "Nightly status" issue, opens
"Nightly failure: Backup Freshness" (`bug`, `source:nightly`) on failure, and closes it on the
next pass.

It needs three repository secrets (Settings -> Secrets and variables -> Actions):

| Secret | Value |
| --- | --- |
| `FAMILY_APP_BACKUP_BUCKET` | the backup bucket's name (kept out of this public repo) |
| `FAMILY_APP_BACKUP_AWS_ACCESS_KEY_ID` | access key of a dedicated, list-only IAM user |
| `FAMILY_APP_BACKUP_AWS_SECRET_ACCESS_KEY` | its secret key |

The IAM user is separate from the server's upload user (`family-app-backup-svc`) and can only list
the backup prefix. It can't read, write or delete a backup. Its inline policy, with the bucket
name filled in:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": "s3:ListBucket",
    "Resource": "arn:aws:s3:::<bucket>",
    "Condition": {"StringLike": {"s3:prefix": ["family-app-db/*"]}}
  }]
}
```

Test it after adding the secrets: Actions -> Backup Freshness -> Run workflow. A manual run doesn't
post to the Nightly status issue; only scheduled runs do.
