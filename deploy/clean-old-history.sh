#!/usr/bin/env bash
# Nightly: keep at most 30 days of change history (django-simple-history),
# matching the Privacy Policy's 30-day backup promise. Run via cron (see
# family-app-history.cron). Mirrors send-weekly-digest.sh's structure.
set -euo pipefail

APP_DIR=/srv/family-app
ENV_FILE=/etc/family-app/env

cd "$APP_DIR"
if [ -f "$ENV_FILE" ]; then
    set -a; source "$ENV_FILE"; set +a
fi

DJANGO_SETTINGS_MODULE=family_project.settings.prod \
    "$APP_DIR/venv/bin/python" manage.py clean_old_history --auto --days 30
