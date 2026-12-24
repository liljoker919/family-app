# Runbook: backup and restore

Where backups go, how to check they're actually happening, and how to restore and verify one.

## Where backups go

Nightly, on the Lightsail box, via cron (`/etc/cron.d/family-app-backup`, installed by
`deploy/setup.sh`):

- `deploy/backup-db-postgres.sh` (current, Postgres) runs `pg_dump` inside the `postgres`
  container and writes `pg-<timestamp>.sql.gz` to `/srv/family-app/backups/`.
- `deploy/backup-db.sh` (pre-Postgres-cutover, SQLite) is the same idea for `db.sqlite3`,
  writing `db-<timestamp>.sqlite3` — superseded once the Postgres cutover
  (`docs/deploy/postgres-migration.md`) is fully in place.

Both scripts keep 30 days locally (`RETENTION_DAYS`) and, **only if `BACKUP_S3_BUCKET` is set**
in `/etc/family-app/env`, also `aws s3 cp` the file to
`s3://$BACKUP_S3_BUCKET/family-app-db/`. If that variable isn't set, the backup exists **only**
on the box itself — it would not survive the instance being lost, not just stopped.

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

   **Postgres:**

   ```bash
   cd /srv/family-app
   gunzip -c backups/pg-<timestamp>.sql.gz | \
     docker compose -f deploy/docker-compose.yml exec -T postgres psql -U "$DB_USER" "$DB_NAME"
   ```

   **SQLite (pre-cutover):**

   ```bash
   cp /srv/family-app/backups/db-<timestamp>.sqlite3 /srv/family-app/db/db.sqlite3
   ```

   Restoring from S3 instead of the local copy: `aws s3 cp s3://$BACKUP_S3_BUCKET/family-app-db/<file> .`
   first, then the same command as above.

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

## Backup-freshness alert

A scheduled check should open an issue (`bug` + `source:nightly`) when the newest backup is
older than 26 hours — see the workflow proposed in #483. Backups never leave the Lightsail box
unless `BACKUP_S3_BUCKET` is configured, so the check reads `/srv/family-app/backups/` over SSH
using the same `LIGHTSAIL_IP`/`LIGHTSAIL_USER`/`LIGHTSAIL_SSH_KEY` secrets `deploy.yml` already
has — it does not need AWS credentials unless the check is changed to verify the **S3** copy
specifically (ask before adding new secrets for that).
