import logging
from datetime import timedelta

from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from core.dashboard_data import _attention_items
from core.models import FamilyAccount

logger = logging.getLogger(__name__)

_SITE_URL = "https://heyfamlyapp.com"


def _week_events(account):
    """#424 — the next 7 days of family calendar events, repeating ones
    expanded, as display lines. Manual events only: external feeds are
    fetched over the network and would make one slow or failing provider
    hold up every family's digest."""
    from calendar_events.recurrence import get_zone, to_wall  # noqa: PLC0415
    from calendar_events.views import iter_manual_events  # noqa: PLC0415

    now = timezone.now()
    lines = []
    for event, _, start, _ in iter_manual_events(account, now, now + timedelta(days=7)):
        wall = to_wall(start, get_zone(event.timezone))
        when = f"{wall:%a %b} {wall.day}"
        if not event.all_day:
            when += ", " + wall.strftime("%I:%M %p").lstrip("0")
        lines.append({"when": when, "title": event.title})
    return lines


class Command(BaseCommand):
    help = (
        "Sends the weekly digest email (overdue tasks, upcoming maintenance/registration, "
        "and this week's calendar events) to every FamilyAccount owner who has "
        "email_weekly_digest enabled and has at least one attention item or event "
        "(#384, #424). Intended to run weekly via cron — see deploy/."
    )

    def handle(self, *args, **options):
        sent, skipped = 0, 0
        for account in FamilyAccount.objects.filter(email_weekly_digest=True, is_active=True):
            attention_items = _attention_items(account)
            week_events = _week_events(account)
            if not attention_items and not week_events:
                skipped += 1
                continue

            for item in attention_items:
                item["url"] = _SITE_URL + item["url"]

            body = render_to_string("emails/weekly_digest.txt", {
                "owner_name": account.owner.first_name or account.owner.username,
                "account_name": account.name,
                "attention_items": attention_items,
                "week_events": week_events,
                "dashboard_url": _SITE_URL + reverse("core:dashboard"),
                "profile_url": _SITE_URL + reverse("core:profile"),
            })

            try:
                send_mail(
                    subject=(
                        f"Your weekly Hey Famly digest — {len(attention_items)} item(s) need attention"
                        if attention_items
                        else "Your week ahead with Hey Famly"
                    ),
                    message=body,
                    from_email=None,
                    recipient_list=[account.email],
                )
                sent += 1
            except Exception:
                # A transient SES/network failure on one account must never
                # stop the digest going out to everyone else.
                logger.exception("Failed to send weekly digest for account %s", account.pk)

        self.stdout.write(self.style.SUCCESS(f"Weekly digest: sent {sent}, skipped {skipped} (nothing to report)."))
