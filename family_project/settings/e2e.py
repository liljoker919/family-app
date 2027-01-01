import os

from .base import BASE_DIR
from .ci import *  # noqa: F401, F403

# Real browser E2E suite (e2e/) — same in-memory-sqlite/CI-key base as unit
# tests (family_project.settings.ci), plus the Stripe test-mode credentials
# #375's Family-tier-upgrade coverage needs. Left blank (billing stays inert,
# see core/views._create_family_checkout_session) when running locally
# without these exported.
STRIPE_LIVE_MODE = False
STRIPE_TEST_SECRET_KEY = os.environ.get("STRIPE_TEST_SECRET_KEY", "")
STRIPE_TEST_PUBLIC_KEY = os.environ.get("STRIPE_TEST_PUBLIC_KEY", "")
STRIPE_FAMILY_PRICE_ID = os.environ.get("STRIPE_FAMILY_PRICE_ID", "")

# The e2e suite drives a real browser against live_server, which needs real
# static files on disk. ci.py (DEBUG=False, no STATICFILES_DIRS) leaves
# WhiteNoise serving only STATIC_ROOT, which nothing here ever collects into
# — every static URL 404s. Falling back to the static finders (app dirs)
# instead serves files straight from source, same as DEBUG=True would.
WHITENOISE_USE_FINDERS = True

# ci.py blanks STATICFILES_DIRS, so the finders above only look in app
# static/ dirs — favicon.png, sidebar_logo.png, img/features/ and img/icons/
# live in the project-level static/ dir and would still 404 without this.
STATICFILES_DIRS = [BASE_DIR / "static"]
