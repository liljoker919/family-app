"""Builds the day and week chore charts (#428)."""

import datetime

from core.models import FamilyMember

from .models import Chore, ChoreCompletion


def week_start(day):
    return day - datetime.timedelta(days=day.weekday())  # Monday


def _chores(account):
    return list(Chore.objects.filter(account=account, is_active=True).prefetch_related("assignees"))


def _done(account, start, end):
    return set(
        ChoreCompletion.objects.filter(chore__account=account, date__gte=start, date__lte=end)
        .values_list("chore_id", "member_id", "date")
    )


def build_day(account, day):
    """One column per member with chores that day, in Family-page order."""
    chores = [c for c in _chores(account) if c.is_due_on(day)]
    done = _done(account, day, day)
    columns = []
    for member in FamilyMember.objects.filter(account=account).order_by("sort_order", "id"):
        items = [
            {"chore": c, "member": member, "date": day, "done": (c.pk, member.pk, day) in done}
            for c in chores
            if any(a.pk == member.pk for a in c.assignees.all())
        ]
        if items:
            columns.append({
                "member": member,
                "items": items,
                "done_count": sum(i["done"] for i in items),
                "total": len(items),
            })
    return columns


def build_week(account, start):
    """Rows of (member, chore) with a cell per day Mon-Sun."""
    days = [start + datetime.timedelta(days=i) for i in range(7)]
    chores = _chores(account)
    done = _done(account, days[0], days[-1])
    rows = []
    for member in FamilyMember.objects.filter(account=account).order_by("sort_order", "id"):
        for chore in chores:
            if not any(a.pk == member.pk for a in chore.assignees.all()):
                continue
            cells = [
                {"chore": chore, "member": member, "date": d, "due": chore.is_due_on(d),
                 "done": (chore.pk, member.pk, d) in done}
                for d in days
            ]
            if any(c["due"] for c in cells):
                rows.append({"member": member, "chore": chore, "cells": cells})
    return days, rows
