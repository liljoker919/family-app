"""#430 — star rules. Every balance change goes through here and lands in
the StarEntry ledger; stars are only spent when a parent approves."""

from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .models import Redemption, StarEntry


class StarError(Exception):
    """A request the rules don't allow; the message is shown to the user."""


def award_for_completion(completion, user=None):
    stars = completion.chore.stars
    if stars:
        StarEntry.objects.create(
            account=completion.chore.account, member=completion.member, amount=stars,
            kind=StarEntry.KIND_CHORE, completion=completion, note=completion.chore.title, created_by=user,
        )


def pending_cost(member):
    return (Redemption.objects.filter(member=member, status=Redemption.STATUS_PENDING)
            .aggregate(total=Sum("cost"))["total"] or 0)


def available(member):
    """Balance minus stars already asked for, so a kid can't ask for two
    rewards with the same stars."""
    return StarEntry.balance(member) - pending_cost(member)


@transaction.atomic
def request_reward(reward, member, user, approve_now=False):
    if not reward.is_active or reward.account_id != member.account_id:
        raise StarError("That reward isn't available.")
    if available(member) < reward.cost:
        raise StarError(f"{member.name} needs {reward.cost} stars for {reward.title}.")
    redemption = Redemption.objects.create(
        account=reward.account, member=member, reward=reward, title=reward.title, cost=reward.cost,
        requested_by=user,
    )
    if approve_now:
        approve(redemption, user)
    return redemption


@transaction.atomic
def approve(redemption, user):
    redemption = Redemption.objects.select_for_update().get(pk=redemption.pk)
    if redemption.status != Redemption.STATUS_PENDING:
        raise StarError("That request was already answered.")
    if StarEntry.balance(redemption.member) < redemption.cost:
        raise StarError(f"{redemption.member.name} doesn't have {redemption.cost} stars anymore.")
    StarEntry.objects.create(
        account=redemption.account, member=redemption.member, amount=-redemption.cost,
        kind=StarEntry.KIND_REWARD, redemption=redemption, note=redemption.title, created_by=user,
    )
    redemption.status = Redemption.STATUS_APPROVED
    redemption.decided_by = user
    redemption.decided_at = timezone.now()
    redemption.save(update_fields=["status", "decided_by", "decided_at"])
    return redemption


@transaction.atomic
def deny(redemption, user):
    redemption = Redemption.objects.select_for_update().get(pk=redemption.pk)
    if redemption.status != Redemption.STATUS_PENDING:
        raise StarError("That request was already answered.")
    redemption.status = Redemption.STATUS_DENIED
    redemption.decided_by = user
    redemption.decided_at = timezone.now()
    redemption.save(update_fields=["status", "decided_by", "decided_at"])
    return redemption


def adjust(member, amount, note, user):
    if not amount:
        raise StarError("Enter a number of stars to add or take away.")
    return StarEntry.objects.create(
        account=member.account, member=member, amount=amount, kind=StarEntry.KIND_ADJUST,
        note=note or ("Bonus stars" if amount > 0 else "Stars taken away"), created_by=user,
    )


def owed(member, balance=None):
    """Money value of unspent stars, or None if the family doesn't use allowance."""
    rate = member.account.allowance_per_star
    if rate is None:
        return None
    return (Decimal(balance if balance is not None else StarEntry.balance(member)) * rate).quantize(Decimal("0.01"))


@transaction.atomic
def pay_out(member, user):
    """Turn all of a member's unspent stars into allowance paid."""
    rate = member.account.allowance_per_star
    if rate is None:
        raise StarError("Set an allowance per star first.")
    stars = available(member)
    if stars <= 0:
        raise StarError(f"{member.name} has no stars to pay out.")
    amount = (Decimal(stars) * rate).quantize(Decimal("0.01"))
    return StarEntry.objects.create(
        account=member.account, member=member, amount=-stars, kind=StarEntry.KIND_PAYOUT,
        note=f"${amount} paid", created_by=user,
    )
