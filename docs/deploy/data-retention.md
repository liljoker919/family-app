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
