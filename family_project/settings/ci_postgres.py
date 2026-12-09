"""CI-only: the ci settings against a real PostgreSQL service container, for
the "Migrations on PostgreSQL" job (#454). Unit tests use in-memory SQLite,
so without this, migrations first ran against Postgres in production."""

import os

from .ci import *  # noqa: F401, F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("DB_NAME", "family_app"),
        "USER": os.environ.get("DB_USER", "postgres"),
        "PASSWORD": os.environ.get("DB_PASSWORD", "postgres"),
        "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("DB_PORT", "5432"),
    }
}
