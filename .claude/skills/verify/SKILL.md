---
name: verify
description: Bring the stack up locally and verify a change in the running app end to end, instead of trusting the diff. Use before saying a change is done.
---

# Verify a change end to end

This repo's Claude Code runs must actually exercise a change in the running app, not just read
the diff. Follow this after making a code change, before reporting it as done.

## 1. Bring the stack up

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt

cp deploy/env.example .env         # only needed to exercise Stripe/SES/Sentry locally

python manage.py migrate --settings=family_project.settings.dev
python manage.py runserver --settings=family_project.settings.dev
```

The dev settings module (`family_project.settings.dev`) uses a local SQLite database
(`db.sqlite3`) and needs no external services — Stripe, SES and Sentry are only exercised if
`.env` is filled in. The server listens on `http://127.0.0.1:8000/`.

## 2. Get signed in as a test user

There's no seed-data management command. Create an account one of these ways:

**A parent/owner account**, via `createsuperuser` + the real signup/onboarding flow, or fastest
for manual checks, the Django shell:

```bash
python manage.py shell --settings=family_project.settings.dev
```

```python
from core.models import FamilyAccount, FamilyMembership
from django.contrib.auth import get_user_model

User = get_user_model()
user = User.objects.create_user(username="verify", email="verify@example.com", password="SuperSecret123!")
account = FamilyAccount.objects.create(
    name="Verify Family",
    slug=FamilyAccount.generate_unique_slug("verify family"),
    owner=user,
    tier="family",          # "free" to check Free-tier gating/caps instead
    onboarding_complete=True,
)
FamilyMembership.objects.create(account=account, user=user, role="owner")
```

This is the same shape the E2E suite uses (`e2e/helpers.py::create_account`) — set `tier="free"`
to check a Free-tier gate or cap, `tier="family"` to reach Family-only modules
(`core/mixins.SubscriptionRequiredMixin`; see `docs/PLANS.md`).

**A kid login:** from the parent account, go to a student's page in School and use **Give
Access** — see `docs/KID_PERMISSIONS.md` for what a kid login can and can't reach
(`StudentAccessMiddleware.ALLOWED_VIEW_NAMES`).

Sign in at `http://127.0.0.1:8000/accounts/login/`.

## 3. Check the change in the running app

Open the app in a browser and exercise the actual change, not just the page it lives on:

- `/dashboard/` — daily command center; most cross-module changes show up here first
- `/help/` — if the change is user-facing, its help topic must exist and reflect the change (#459)
- the module's own URL prefix: `/vehicles/`, `/property/`, `/calendar/`, `/vacations/`,
  `/cookbook/`, `/shopping/`, `/tasks/`, `/school/`, `/chores/`
- `/profile/` — plan/tier, member list, data export
- browser devtools console: no new JS errors; network tab: no new 4xx/5xx from the pages touched

Things to actually look for, not just "the page loads":
- the specific field/button/behavior the issue's acceptance criteria describe is present and does
  what they say
- a Free-tier account sees the gate/cap `docs/PLANS.md` says for that module, a Family-tier
  account doesn't
- a kid login can reach what `docs/KID_PERMISSIONS.md` says and nothing more
- no console/server errors introduced by the change (check `runserver`'s stdout too)

### Display / kiosk mode

If the change touches `display/` (wall tablet / kiosk mode, #432):

1. As the parent, go to `/display/devices/` and add a device — this issues a pairing code via
   **New code** (`display:device_new_code`).
2. In a separate browser context (or incognito window, so it doesn't share the parent's session)
   open `/display/pair/` and enter the code. This sets the device's cookie
   (`display.auth.COOKIE_NAME`) and redirects to `/display/` (`display:home`).
3. From there the tablet view only lets you view today/week/chores/lists/meals panels and tick
   chores/routine steps/list items — it should never reach parent-only pages. Revoke the device
   afterwards from `/display/devices/` (**Remove**) to confirm `display:device_revoke` kills the
   session.

## 4. Run the automated tests

```bash
python manage.py test --settings=family_project.settings.ci --verbosity=2

pip install -r requirements-dev.txt
playwright install --with-deps chromium
python -m pytest e2e/ --ignore=e2e/browserstack_smoke
```

Add a unit test (and an E2E test if the change is user-facing and reachable through a browser
flow) for anything not already covered — see CLAUDE.md's "write the tests for each acceptance
criterion first" rule.
