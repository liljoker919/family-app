"""#385 — business numbers for the staff-only ops dashboard (/ops/).

Account-agnostic, unlike the per-family /dashboard/. Revenue counts only
real subscribers (`tier == family`); comped accounts (#389) are shown as
their own group and never count as revenue (docs/PLANS.md).
"""

import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.db.models.functions import TruncWeek
from django.utils import timezone

from .models import FamilyAccount

# Monthly list price of the Family plan. An estimate until real Stripe
# revenue is pulled in (no discounts, refunds or failed payments).
FAMILY_PRICE_MONTHLY = Decimal("4.99")

SIGNUP_WEEKS = 8


def _week_start(day):
    return day - datetime.timedelta(days=day.weekday())  # Monday, like TruncWeek


def build_ops_context(now=None):
    now = now or timezone.now()
    today = timezone.localdate(now)
    accounts = FamilyAccount.objects.all()

    paying = Q(tier=FamilyAccount.TIER_FAMILY)
    comped = Q(comped=True) & ~paying
    # The cancellation webhook (#382) flips a subscriber back to Free and
    # sets is_active=False, so that pair marks a family that once paid.
    churned = Q(tier=FamilyAccount.TIER_FREE, is_active=False, comped=False)
    free = Q(tier=FamilyAccount.TIER_FREE, is_active=True, comped=False)

    # n_ prefix: an aggregate can't share a name with a model field (comped).
    totals = accounts.aggregate(
        n_total=Count("id"),
        n_paying=Count("id", filter=paying),
        n_comped=Count("id", filter=comped),
        n_free=Count("id", filter=free),
        n_churned=Count("id", filter=churned),
        n_onboarded=Count("id", filter=Q(onboarding_complete=True)),
    )
    counts = {key[2:]: value for key, value in totals.items()}

    ever_paid = counts["paying"] + counts["churned"]
    churn_rate = round(100 * counts["churned"] / ever_paid) if ever_paid else None
    paid_share = round(100 * counts["paying"] / counts["total"]) if counts["total"] else None

    week_start = _week_start(today)
    month_start = today.replace(day=1)
    first_week = week_start - datetime.timedelta(weeks=SIGNUP_WEEKS - 1)
    by_week = dict(
        accounts.filter(created_at__date__gte=first_week)
        .annotate(week=TruncWeek("created_at"))
        .values_list("week")
        .annotate(n=Count("id"))
        .values_list("week", "n")
    )
    by_week = {(w.date() if isinstance(w, datetime.datetime) else w): n for w, n in by_week.items()}
    weeks = [first_week + datetime.timedelta(weeks=i) for i in range(SIGNUP_WEEKS)]
    signup_weeks = [{"week": w, "count": by_week.get(w, 0)} for w in reversed(weeks)]
    peak = max((row["count"] for row in signup_weeks), default=0) or 1
    for row in signup_weeks:
        row["bar"] = round(100 * row["count"] / peak)

    User = get_user_model()
    seven_days_ago = now - datetime.timedelta(days=7)
    users = User.objects.filter(is_active=True).aggregate(
        total=Count("id"),
        active_7d=Count("id", filter=Q(last_login__gte=seven_days_ago)),
    )

    return {
        "counts": counts,
        "mrr": FAMILY_PRICE_MONTHLY * counts["paying"],
        "price": FAMILY_PRICE_MONTHLY,
        "churn_rate": churn_rate,
        "paid_share": paid_share,
        "signups_this_week": accounts.filter(created_at__date__gte=week_start).count(),
        "signups_this_month": accounts.filter(created_at__date__gte=month_start).count(),
        "signup_weeks": signup_weeks,
        "users": users,
        "recent_accounts": accounts.select_related("owner").order_by("-created_at")[:10],
        "comped_accounts": accounts.filter(comped).select_related("owner").order_by("name"),
        "generated_at": now,
    }
