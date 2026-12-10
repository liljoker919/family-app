"""#375 — Free -> Family upgrade through Stripe's real test-mode Checkout
(not mocked): the multi-page redirect (app -> Stripe-hosted checkout -> back
to app) is exactly what a unit test can't catch.

Requires STRIPE_TEST_SECRET_KEY/STRIPE_TEST_PUBLIC_KEY/STRIPE_FAMILY_PRICE_ID
(same pattern core.views._create_family_checkout_session already uses, and
the same env vars OnboardingPlanViewTestCase's Stripe-touching tests expect)
— stays inert and skips, like billing itself, until they're configured as CI
secrets. Not wired into e2e.yml's PR-blocking path (#376): this hits a real
external service, so it runs on the weekly schedule only.

Webhook delivery has no publicly-routable target to reach in CI (GitHub-hosted
runners aren't), so instead of standing up Stripe CLI's `stripe listen
--forward-to`, this pulls the real `customer.subscription.created` event
Checkout produced straight from the Stripe API and feeds it through
djstripe's own `Event.process()` — the same sync + signal-dispatch a live
webhook delivery would have triggered, without needing one.
"""

import pytest
from django.conf import settings
from playwright.sync_api import expect

pytestmark = pytest.mark.django_db

PASSWORD = "SuperSecret123!"

STRIPE_CONFIGURED = bool(settings.STRIPE_TEST_SECRET_KEY and settings.STRIPE_FAMILY_PRICE_ID)


@pytest.mark.skipif(
    not STRIPE_CONFIGURED,
    reason=(
        "STRIPE_TEST_SECRET_KEY/STRIPE_FAMILY_PRICE_ID not set — Family-plan "
        "checkout stays inert without them (core.views._create_family_checkout_session)"
    ),
)
def test_family_tier_upgrade_via_stripe_checkout(live_server, page):
    import stripe  # noqa: PLC0415
    from djstripe.models import Customer  # noqa: PLC0415
    from djstripe.models import Event as DjstripeEvent  # noqa: PLC0415

    from core.models import FamilyAccount  # noqa: PLC0415

    stripe.api_key = settings.STRIPE_TEST_SECRET_KEY

    # Sign up + skip the invite step, same as #373, to reach the plan step
    # with a real onboarding-owned account (Stripe Checkout needs a real
    # dj-stripe Customer tied to one, created lazily by
    # _create_family_checkout_session).
    page.goto(f"{live_server.url}/onboarding/signup/")
    page.fill("#id_family_name", "Stripe Test Family")
    page.fill("#id_username", "e2e_stripe_user")
    page.fill("#id_email", "e2e_stripe_user@example.com")
    page.fill("#id_password1", PASSWORD)
    page.fill("#id_password2", PASSWORD)
    page.get_by_role("button", name="Create my family's account").click()
    page.wait_for_url("**/onboarding/invite/")
    page.get_by_role("link", name="Continue").click()
    page.wait_for_url("**/onboarding/plan/")

    page.get_by_role("button", name="Subscribe — $4.99/mo").click()
    page.wait_for_url("https://checkout.stripe.com/**", timeout=30000)

    # Stripe's hosted test-mode Checkout page — documented always-succeeds
    # test card (https://stripe.com/docs/testing#cards). Selectors are
    # Stripe's own public Checkout page, addressed by label/placeholder
    # rather than guessed element IDs since Stripe owns and can change that
    # markup independently of this app.
    try:
        _pay_with_test_card(page)
    except Exception:
        # Stripe owns this page and changes it; keep a copy of what it looked
        # like so the fix doesn't have to be guessed (uploaded with the
        # e2e-test-results artifact).
        import pathlib  # noqa: PLC0415

        out = pathlib.Path("test-results")
        out.mkdir(exist_ok=True)
        (out / "stripe-checkout-page.html").write_text(page.content(), encoding="utf-8")
        raise

    # Back on the app — the Checkout session's success_url is onboarding_complete.
    page.wait_for_url(f"{live_server.url}/**", timeout=30000)

    account = FamilyAccount.objects.get(name="Stripe Test Family")
    customer = Customer.objects.get(subscriber_id=account.pk)

    subscription_created = next(
        e
        for e in stripe.Event.list(type="customer.subscription.created", limit=10).auto_paging_iter()
        if e["data"]["object"]["customer"] == customer.id
    )
    DjstripeEvent.process(subscription_created)

    account.refresh_from_db()
    assert account.tier == FamilyAccount.TIER_FAMILY

    # Previously Family-tier-gated modules (#308) are now reachable. A fresh
    # sign-up must confirm its email before using the app (#377); stand in
    # for clicking the emailed link, which this test has no inbox for.
    from django.utils import timezone  # noqa: PLC0415

    from core.models import EmailVerification  # noqa: PLC0415

    EmailVerification.objects.filter(user__username=account.owner.username).update(
        verified=True, verified_at=timezone.now(),
    )
    page.goto(f"{live_server.url}/vehicles/")
    expect(page).to_have_title("Vehicles — Hey Famly")



def _in_any_frame(page, make, timeout=30.0):
    """Stripe's newer Checkout renders the payment form inside its own
    (sometimes nested) iframes, so look in every frame, not just the page.
    `make(frame)` builds the locator; returns the first visible match."""
    import time  # noqa: PLC0415

    deadline = time.monotonic() + timeout
    while True:
        for frame in page.frames:
            try:
                loc = make(frame).first
                if loc.count() and loc.is_visible():
                    return loc
            except Exception:  # noqa: S112 — a frame can detach mid-scan
                continue
        if time.monotonic() > deadline:
            raise AssertionError("not found in any Stripe frame")
        page.wait_for_timeout(500)


def _maybe_in_any_frame(page, make, timeout=3.0):
    try:
        return _in_any_frame(page, make, timeout)
    except AssertionError:
        return None


def _pay_with_test_card(page):
    """Fill Stripe's hosted Checkout with the always-succeeds test card.

    The email is left alone: the app passes the account's email to Checkout,
    so Stripe shows it pre-filled and locked. With several payment methods
    enabled (Card, Klarna, Cash App, Bank...) the card fields only appear
    once "Card" is picked."""
    # Stripe has used both sets of placeholders; accept either.
    def field(*placeholders):
        def make(frame):
            loc = frame.get_by_placeholder(placeholders[0], exact=True)
            for ph in placeholders[1:]:
                loc = loc.or_(frame.get_by_placeholder(ph, exact=True))
            return loc
        return make

    card_number_field = field("Card number", "1234 1234 1234 1234")
    _in_any_frame(page, lambda f: f.get_by_text("Card", exact=True))
    card_number = _maybe_in_any_frame(page, card_number_field)
    if card_number is None:
        option = _maybe_in_any_frame(page, lambda f: f.get_by_test_id("card-accordion-item-button"))
        (option or _in_any_frame(page, lambda f: f.get_by_text("Card", exact=True))).click()
        card_number = _in_any_frame(page, card_number_field)
    card_number.fill("4242424242424242")
    _in_any_frame(page, field("MM / YY")).fill("12/34")
    _in_any_frame(page, field("Security code", "CVC")).fill("123")
    for make, value in [(field("First and last name", "Full name on card"), "E2E Test"),
                        (field("ZIP code", "ZIP"), "27601")]:
        found = _maybe_in_any_frame(page, make)
        if found is not None:
            found.fill(value)
    # Stripe Link's "Save my information" comes pre-ticked and then demands
    # a mobile number; a test card checkout doesn't want either.
    save_info = _maybe_in_any_frame(page, lambda f: f.get_by_label("Save my information for faster checkout"))
    if save_info is not None and save_info.is_checked():
        save_info.uncheck(force=True)
    submit = _maybe_in_any_frame(page, lambda f: f.get_by_test_id("hosted-payment-submit-button"))
    (submit or _in_any_frame(page, lambda f: f.get_by_role("button", name="Subscribe", exact=True))).click()
