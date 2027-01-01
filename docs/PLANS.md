# Free vs. Family plan rules (#446)

The source of truth for what each plan includes. Every new feature gets a row here
before it ships, and the PR template asks for it.

**How gating works**

- **Whole module is Family-only:** add `SubscriptionRequiredMixin` (from `core/mixins.py`)
  to every view, right after `LoginRequiredMixin`. Free accounts get redirected to the
  upgrade page (`core:upgrade_required`). Add a test for each gated view.
- **Always check `account.has_family_access`, never `tier` on its own.** It's true for
  paying Family accounts and for **comped** ones (#389). Staff comp an account in admin
  (Family accounts → tick *Comped*, add a *Comp note*) for beta families or the E2E test
  account. `tier` stays whatever Stripe says, so revenue reports should count
  `account.is_paying` (or `tier == "family"`) and show comped accounts separately.
- **Free with a cap:** check the cap where things get created. Redirect to the upgrade
  page with a message once the cap is hit. Anything made before the cap existed stays.
  Example: `ShoppingList.can_add()` and `FREE_LIST_LIMIT`.
- **Copy to update when a rule changes:**
  - the landing page pricing cards (`templates/core/landing.html`)
  - `templates/core/upgrade_required.html`
  - the help Plans section (`templates/help/topics/account.html`)
  - the plan line on the profile page and on the onboarding plan step
  - the subscription emails in `core/stripe_handlers.py`
  - the Plans & billing section of the Terms of Service (`templates/core/terms_of_service.html`)

## Current modules

| Feature | Free | Family | Enforced by |
|---|---|---|---|
| Dashboard | ✓ | ✓ | — |
| Tasks, including repeating tasks (#425) | ✓ | ✓ | — |
| Lists (#431) | Up to **3** lists, Groceries included | Unlimited | `ShoppingList.can_add`, `ListCreateView` |
| Family members | Up to **2** (members plus pending invites) | Unlimited | `SendInviteView` |
| Calendar, including repeating events (#424) and member colors (#427) | — | ✓ | `SubscriptionRequiredMixin` |
| Calendar feeds (Google/Outlook/iCloud, read-only) | — | ✓ | `SubscriptionRequiredMixin` |
| Cookbook & Meal Plan | — | ✓ | `SubscriptionRequiredMixin` |
| Vehicles | — | ✓ | `SubscriptionRequiredMixin` |
| Home Maintenance | — | ✓ | `SubscriptionRequiredMixin` |
| Vacations | — | ✓ | `SubscriptionRequiredMixin` |
| School, including kid logins | — | ✓ | `SubscriptionRequiredMixin` |
| Routines (#429) | — | ✓ | `SubscriptionRequiredMixin`; step tick view checks `has_family_access` |
| Stars, rewards & allowance (#430) | — | ✓ | Part of Chores (`SubscriptionRequiredMixin`) |
| Dashboard chores & routines summary | — | ✓ | Hidden unless `has_family_access` |
| Chore chart (#428) | — | ✓ | `SubscriptionRequiredMixin`; tick view checks `has_family_access` |
| Wall display / kiosk mode (#432) | — | ✓ | `SubscriptionRequiredMixin` on the Displays page; `display.auth.device_required` pauses a paired display (and pairing refuses) without Family access |
| Wall display photo screensaver (#433) | — | Up to **200** photos, 15 MB per upload | `SubscriptionRequiredMixin` on the Photos page; `MAX_PHOTOS` in `display/photos.py` |
| Help Center and What's New | ✓ | ✓ | — |
| Install to home screen (#506) | ✓ | ✓ | — (push notifications, the next #438 child, stay Family-only) |

Member colors and repeating events are part of the calendar, so they come with the
Family plan. The member colors themselves (the Family page) are on both plans.

## Planned features

| Feature | Plan | Notes |
|---|---|---|
| Push notifications (#438) | Family | |
| Recipe URL import (#441) | Family | Part of Cookbook, which is already Family-only |
| Magic Import (#443) | Family | |
