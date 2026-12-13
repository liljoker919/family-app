from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Local apps
    "core",
    "vehicles",
    "property",
    "calendar_events",
    "vacations",
    # Utilities
    "django.contrib.humanize",
    "simple_history",
    "cookbook",
    "shopping",
    "tasks",
    "school",
    "chores",
    "display",
    "helpcenter",
    "djstripe",
    "django_ses",
    "invitations",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.middleware.TenantMiddleware",
    "core.middleware.StudentAccessMiddleware",
    "core.middleware.EmailVerificationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "simple_history.middleware.HistoryRequestMiddleware",
]

ROOT_URLCONF = "family_project.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.umami",
                "helpcenter.context_processors.help_links",
            ],
        },
    },
]

WSGI_APPLICATION = "family_project.wsgi.application"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/New_York"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

# User-uploaded media (currently just profile avatars, #313). No S3 bucket
# exists yet — local disk by default everywhere; prod.py switches to S3 the
# moment AWS_STORAGE_BUCKET_NAME is set, no code changes needed.
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# #433 — family photos for the wall display. Deliberately NOT under
# MEDIA_ROOT/MEDIA_URL: they're private, served only through
# display.views.photo_file after checking the device or the parent's login.
PRIVATE_MEDIA_ROOT = BASE_DIR / "private_media"

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    "photos": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": PRIVATE_MEDIA_ROOT, "base_url": "/no-public-url/"},
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/dashboard/"
LOGOUT_REDIRECT_URL = "/accounts/login/"

# #359: household app, not a banking app — a week-long absolute timeout
# balances convenience on personal devices against not staying logged in
# indefinitely on a shared/borrowed one. (Django default is 2 weeks.)
SESSION_COOKIE_AGE = 60 * 60 * 24 * 7

# dj-stripe: the paying subscriber is a FamilyAccount, not a User — set in base.py
# (not just prod.py) so every environment's migrations agree on the FK target.
DJSTRIPE_SUBSCRIBER_MODEL = "core.FamilyAccount"
DJSTRIPE_SUBSCRIBER_MODEL_REQUEST_CALLBACK = "core.djstripe_callbacks.get_subscriber_for_request"
# Required since dj-stripe 2.4, no default. "id" (Stripe's own string ID) is
# recommended for new installations — this is one, there's no prior data.
DJSTRIPE_FOREIGN_KEY_TO_FIELD = "id"

# django-invitations: this app has no django-allauth, so acceptance is wired
# through a custom adapter + signal (core/invitations_adapter.py) instead of
# allauth's user_signed_up. ACCEPT_INVITE_AFTER_SIGNUP=True means clicking the
# emailed link only verifies/stashes the email and redirects to signup — the
# invitation isn't actually marked accepted (and no FamilyMembership created)
# until that signup form is actually submitted successfully.
INVITATIONS_ADAPTER = "core.invitations_adapter.FamlyAppInvitationsAdapter"
INVITATIONS_ACCEPT_INVITE_AFTER_SIGNUP = True
INVITATIONS_SIGNUP_REDIRECT = "core:onboarding_signup"
INVITATIONS_CONFIRMATION_URL_NAME = "invitations:accept-invite"
