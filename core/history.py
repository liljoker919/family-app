"""Keeps django-simple-history from holding on to deleted data.

The Privacy Policy promises that deleted data leaves the live service right
away and backups within 30 days. simple-history would otherwise keep a copy of
every version of a record, including a "deleted" copy, forever. So:

- ``purge_account_history(account)`` removes every historical row belonging to
  a family account (AccountDeleteView calls it before deleting the account).
- ``purge_instance_history`` (a post_delete receiver, connected in
  CoreConfig.ready for every model with HistoricalRecords) removes a record's
  history when the record itself is deleted.
- ``manage.py purge_orphaned_history`` cleans up history left behind before this.
- ``manage.py clean_old_history --auto --days 30`` (simple-history's own command,
  run nightly from deploy/) caps everything else at 30 days.

All of them walk ``simple_history.models.registered_models``, so a model that
gains HistoricalRecords later is covered without changes here. To keep history
for a model after its rows are deleted, set ``keep_history_on_delete = True`` on
the model; it's then skipped by the post_delete purge and the orphan clean-up
(account deletion still removes it).
"""

from simple_history.models import registered_models
from simple_history.utils import get_history_model_for_model

from .models import FamilyAccount

_MAX_DEPTH = 4


def history_models():
    """[(model, history_model)] for every model with HistoricalRecords."""
    return [(model, get_history_model_for_model(model)) for model in registered_models.values()]


def keeps_history_on_delete(model):
    return getattr(model, "keep_history_on_delete", False)


def account_link(model, _depth=0):
    """How rows of ``model`` reach their FamilyAccount: ("account", None) for a
    direct ``account`` FK, (fk_name, parent_model) via a parent, or None."""
    if _depth > _MAX_DEPTH:
        return None
    fields = [f for f in model._meta.fields if f.many_to_one and f.related_model is not None]
    for field in fields:
        if field.name == "account" and field.related_model is FamilyAccount:
            return ("account", None)
    for field in fields:
        parent = field.related_model
        if parent is model or parent is FamilyAccount:
            continue
        if account_link(parent, _depth + 1) is not None:
            return (field.name, parent)
    return None


def account_object_ids(model, account, _cache=None):
    """Primary keys of ``model`` rows that belong to ``account``, whether the
    row still exists or only survives in history (e.g. a reservation whose
    trip was deleted earlier)."""
    cache = {} if _cache is None else _cache
    if model in cache:
        return cache[model]
    link = account_link(model)
    if link is None:
        raise LookupError(f"{model._meta.label} has no path to a FamilyAccount")
    fk_name, parent = link
    attname = model._meta.get_field(fk_name).attname
    lookup = {attname: account.pk} if parent is None else {
        f"{attname}__in": account_object_ids(parent, account, cache)}
    pk_name = model._meta.pk.attname
    ids = set(model._base_manager.filter(**lookup).values_list(pk_name, flat=True))
    if model in registered_models.values():
        history = get_history_model_for_model(model)
        ids |= set(history.objects.filter(**lookup).values_list(pk_name, flat=True))
    cache[model] = ids
    return ids


def purge_account_history(account):
    """Delete every historical row that belongs to ``account``. Call it before
    deleting the account, while the rows can still be traced back to it.
    Returns {model label: rows deleted}."""
    cache = {}
    counts = {}
    for model, history in history_models():
        ids = account_object_ids(model, account, cache)
        deleted, _ = history.objects.filter(**{f"{model._meta.pk.attname}__in": ids}).delete()
        counts[model._meta.label] = deleted
    return counts


def purge_instance_history(sender, instance, using=None, **kwargs):
    """post_delete: a deleted record takes all its history with it, including
    the "-" (deleted) row simple-history's own post_delete just wrote."""
    if keeps_history_on_delete(sender):
        return
    history = get_history_model_for_model(sender)
    history.objects.using(using).filter(**{sender._meta.pk.attname: instance.pk}).delete()


def orphaned_history(model, history):
    """Historical rows whose record no longer exists (deleted on its own, or
    with its parent or whole family account)."""
    pk_name = model._meta.pk.attname
    return history.objects.exclude(**{f"{pk_name}__in": model._base_manager.values(pk_name)})
