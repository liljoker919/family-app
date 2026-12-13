import os

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration

from .base import *  # noqa: F401, F403

DEBUG = False

SENTRY_DSN = os.environ.get("SENTRY_DSN", "")
if SENTRY_DSN:
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[DjangoIntegration()],
        traces_sample_rate=0.1,
        send_default_pii=False,
        # Keep family content (including what kids type) out of error reports:
        # no request bodies and no stack-frame local variables, only the
        # traceback, URL path and exception message.
        max_request_body_size="never",
        include_local_variables=False,
    )

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]

ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")
    if h.strip()
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ["DB_NAME"],
        "USER": os.environ["DB_USER"],
        "PASSWORD": os.environ["DB_PASSWORD"],
        "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("DB_PORT", "5432"),
    }
}

# User-uploaded media (avatars, #313): local disk on the Lightsail box by
# default, matching how the box already works today — no S3 bucket exists
# yet. Set AWS_STORAGE_BUCKET_NAME (+ AWS_S3_ACCESS_KEY_ID/SECRET_ACCESS_KEY,
# a dedicated least-privilege IAM user, same pattern as AWS_SES_* above) to
# switch to S3 with zero code changes.
AWS_STORAGE_BUCKET_NAME = os.environ.get("AWS_STORAGE_BUCKET_NAME", "")
if AWS_STORAGE_BUCKET_NAME:
    AWS_S3_ACCESS_KEY_ID = os.environ.get("AWS_S3_ACCESS_KEY_ID", "")
    AWS_S3_SECRET_ACCESS_KEY = os.environ.get("AWS_S3_SECRET_ACCESS_KEY", "")
    AWS_S3_REGION_NAME = os.environ.get("AWS_S3_REGION_NAME", "us-east-1")
    AWS_DEFAULT_ACL = None
    AWS_QUERYSTRING_AUTH = False
    DEFAULT_STORAGE_BACKEND = "storages.backends.s3.S3Storage"
else:
    DEFAULT_STORAGE_BACKEND = "django.core.files.storage.FileSystemStorage"

# #433 — family photos are private: on S3 they live under their own prefix
# with no public ACL and signed URLs only; on local disk they're outside
# MEDIA_ROOT, which nginx never serves. The app streams them itself after an
# access check (display.views.photo_file), so no public URL ever exists.
if AWS_STORAGE_BUCKET_NAME:
    PHOTO_STORAGE = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {"location": "private/photos", "default_acl": "private", "querystring_auth": True},
    }
else:
    PHOTO_STORAGE = {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": PRIVATE_MEDIA_ROOT, "base_url": "/no-public-url/"},  # noqa: F405
    }

STORAGES = {
    "default": {
        "BACKEND": DEFAULT_STORAGE_BACKEND,
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
    "photos": PHOTO_STORAGE,
}

# Stripe / dj-stripe — blank until a real Stripe account exists; djstripe's own
# settings shim defaults every one of these to "" / False, so the app runs fine
# with billing simply inert until they're set.
STRIPE_LIVE_MODE = os.environ.get("STRIPE_LIVE_MODE", "false").lower() == "true"
STRIPE_TEST_SECRET_KEY = os.environ.get("STRIPE_TEST_SECRET_KEY", "")
STRIPE_LIVE_SECRET_KEY = os.environ.get("STRIPE_LIVE_SECRET_KEY", "")
STRIPE_TEST_PUBLIC_KEY = os.environ.get("STRIPE_TEST_PUBLIC_KEY", "")
STRIPE_LIVE_PUBLIC_KEY = os.environ.get("STRIPE_LIVE_PUBLIC_KEY", "")

# Stripe Price ID for the Family ($4.99/mo) plan — created by hand in the
# Stripe dashboard's Products page (no API for this in the free-tier launch
# flow). Onboarding's plan-selection step stays inert (redirects back with an
# error) until this is set.
STRIPE_FAMILY_PRICE_ID = os.environ.get("STRIPE_FAMILY_PRICE_ID", "")

# Self-hosted Umami (cookieless analytics, #358) — the "website" entry is
# created by hand in Umami's own admin UI (see docs/deploy/umami-analytics.md)
# after the box-side setup, which is where this ID comes from. The landing
# page's tracking script stays unrendered until it's set.
UMAMI_WEBSITE_ID = os.environ.get("UMAMI_WEBSITE_ID", "")

# Transactional email via Amazon SES (heyfamlyapp.com verified domain identity).
EMAIL_BACKEND = "django_ses.SESBackend"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "noreply@heyfamlyapp.com")
AWS_SES_REGION_NAME = os.environ.get("AWS_SES_REGION_NAME", "us-east-1")
AWS_SES_REGION_ENDPOINT = os.environ.get("AWS_SES_REGION_ENDPOINT", "email.us-east-1.amazonaws.com")
# Dedicated least-privilege IAM user (ses:SendEmail/SendRawEmail only) — not
# the backup-service or admin credentials used elsewhere on this box.
AWS_SES_ACCESS_KEY_ID = os.environ.get("AWS_SES_ACCESS_KEY_ID", "")
AWS_SES_SECRET_ACCESS_KEY = os.environ.get("AWS_SES_SECRET_ACCESS_KEY", "")

SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
# prod.py only ever runs in production — there's no legitimate case where it
# should serve plain HTTP or send cookies without the Secure flag, so these
# are unconditional rather than env-gated (#343: the previous env-var-gated
# version defaulted to insecure if the var was ever unset/misspelled).
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
X_FRAME_OPTIONS = "DENY"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "file": {
            "level": "WARNING",
            "class": "logging.FileHandler",
            "filename": "/var/log/family-app/django.log",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["file"],
        "level": "WARNING",
    },
}
