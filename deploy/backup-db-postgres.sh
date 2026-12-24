#!/usr/bin/env bash
# Nightly Postgres backup, run on the Lightsail instance via cron
# (deploy/family-app-backup.cron, installed by deploy/setup.sh).
# gzip'd pg_dump -> 30 days of local copies -> s3://$BACKUP_S3_BUCKET/family-app-db/.
# Follows the shared backup standard (#489; sports_analytics #635, #1086).
#
# Runs as ec2-user, never via sudo: the Docker Compose plugin is installed for
# ec2-user only (docs/deploy/postgres-migration.md, step 1).
set -euo pipefail

APP_DIR="${APP_DIR:-/srv/family-app}"
BACKUP_DIR="${BACKUP_DIR:-$APP_DIR/backups}"
ENV_FILE="${ENV_FILE:-/etc/family-app/env}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
COMPOSE_FILE="${COMPOSE_FILE:-$APP_DIR/deploy/docker-compose.yml}"
S3_PREFIX="family-app-db/"

mkdir -p "$BACKUP_DIR"

set -a
source <(sudo cat "$ENV_FILE")
set +a

TIMESTAMP=$(date +%Y%m%d-%H%M%S)
BACKUP_FILE="$BACKUP_DIR/pg-$TIMESTAMP.sql.gz"

# Check pg_dump's own exit status: with only `pipefail`, a failed dump still
# leaves a small, valid gzip file behind. pg_dump ends every complete dump with
# "-- PostgreSQL database dump complete", so a dump without it is truncated.
set +e
docker compose -f "$COMPOSE_FILE" \
    exec -T postgres pg_dump -U "$DB_USER" "$DB_NAME" | gzip > "$BACKUP_FILE"
dump_status="${PIPESTATUS[0]}"
set -e

if [ "$dump_status" -ne 0 ] \
    || ! gzip -cd "$BACKUP_FILE" 2>/dev/null | tail -n 5 | grep -q "PostgreSQL database dump complete"; then
    echo "ERROR: pg_dump failed (exit $dump_status) or the dump is empty or truncated: $BACKUP_FILE" >&2
    rm -f "$BACKUP_FILE"
    exit 1
fi

find "$BACKUP_DIR" -name "pg-*.sql.gz" -mtime "+$RETENTION_DAYS" -delete

if [ -n "${BACKUP_S3_BUCKET:-}" ]; then
    aws s3 cp "$BACKUP_FILE" "s3://$BACKUP_S3_BUCKET/$S3_PREFIX"
else
    echo "WARNING: BACKUP_S3_BUCKET is not set in $ENV_FILE: skipping the S3 upload." \
         "This dump exists only on this server." >&2
fi

echo "Backup complete: $BACKUP_FILE ($(stat -c %s "$BACKUP_FILE") bytes)"
