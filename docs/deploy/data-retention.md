# Data retention: server-side settings

The Privacy Policy (`templates/core/privacy_policy.html`, "Data retention and deletion"
and "Children's privacy") promises:

- deleted data is gone from backups **within 30 days**
- web server logs are kept **no more than 30 days**

The amended COPPA rule (in force since April 22, 2026) bans keeping children's
information indefinitely, so these settings must actually be in place, not just written down.
None of them live in this repo's code, so check them whenever the server or bucket changes.

## 1. S3 backups expire after 30 days

`deploy/backup-db-postgres.sh` deletes local dumps older than 30 days, but the copies it
uploads to `s3://$BACKUP_S3_BUCKET/family-app-db/` are kept forever unless the bucket has a
lifecycle rule. Add one (run anywhere the AWS CLI has access to the bucket):

```bash
aws s3api put-bucket-lifecycle-configuration --bucket "$BACKUP_S3_BUCKET" \
  --lifecycle-configuration '{
    "Rules": [{
      "ID": "expire-db-backups-30d",
      "Filter": {"Prefix": "family-app-db/"},
      "Status": "Enabled",
      "Expiration": {"Days": 30},
      "NoncurrentVersionExpiration": {"NoncurrentDays": 1}
    }]
  }'

# Check it took:
aws s3api get-bucket-lifecycle-configuration --bucket "$BACKUP_S3_BUCKET"
```

**Status (2026-12-24):** done. The bucket has the rule `expire-family-app-db-30d` (prefix `family-app-db/`, expire after 30 days), added in the S3 console (#489).

If the bucket already has other rules, `put-bucket-lifecycle-configuration` **replaces** them.
Get the current rules first and include them in the new configuration.

Also delete the leftover one-off copies from the SQLite → Postgres move (`.sqlite3` file and
`data_backup.json`, see `postgres-migration.md`). Their 90-day rollback window has passed.

## 2. Web server logs: 30 days or less

Check nginx's logrotate config (`/etc/logrotate.d/nginx`): `daily` + `rotate 14` (the usual
default) or anything ≤ 30 days is fine. Docker/journald logs: check `docker inspect` log options
(`max-size`/`max-file`) or `journalctl --disk-usage` and `/etc/systemd/journald.conf`
(`MaxRetentionSec=30day`).

## 3. Sentry

`family_project/settings/prod.py` sends no PII, no request bodies and no local variables.
In Sentry → Settings → Data Retention (or your plan's default), keep events ≤ 90 days.

## 4. Change history (django-simple-history): 30 days

Some models keep a change history (the admin "History" button): `HistoricalRecords` on
vehicles, property, vacations, cookbook, tasks and school. Without limits it kept every
version forever, including copies of deleted records. Now (`core/history.py`):

- **Deleting a record deletes its history** (post_delete receiver on every model with
  `HistoricalRecords`). Set `keep_history_on_delete = True` on a model to opt out.
- **Deleting a family account deletes all its history** (`purge_account_history`, called by
  `AccountDeleteView` in the same transaction, before the account is deleted).
- **Nothing is kept longer than 30 days**: `deploy/clean-old-history.sh` runs simple-history's
  `clean_old_history --auto --days 30` nightly at 3:30am.

A new model with `HistoricalRecords` is covered automatically. `core/tests_history.py` fails if
it has no path to a `FamilyAccount`.

### One-time steps on the existing server

```bash
# 1. Install the nightly clean-up (setup.sh does this on a fresh box).
sudo cp /srv/family-app/deploy/family-app-history.cron /etc/cron.d/family-app-history
sudo chmod 644 /etc/cron.d/family-app-history

# 2. Remove history left behind by records deleted before this shipped.
cd /srv/family-app && set -a && source /etc/family-app/env && set +a
export DJANGO_SETTINGS_MODULE=family_project.settings.prod
venv/bin/python manage.py purge_orphaned_history --dry-run   # counts per model, changes nothing
venv/bin/python manage.py purge_orphaned_history             # then the real run

# 3. Trim everything else to 30 days now rather than waiting for 3:30am.
venv/bin/python manage.py clean_old_history --auto --days 30 --dry
venv/bin/python manage.py clean_old_history --auto --days 30
```

Existing backups still hold the old history until they expire (section 1).
