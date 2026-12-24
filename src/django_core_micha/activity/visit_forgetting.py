"""Forgetting who (DCM-ACT-2, F11 to F13): the work of the nightly command.

Three steps per app, each safe to repeat:

1. Objects the app says have ended get their two numbers fixed and their
   `ActivityOpening` rows deleted. Opening rows of every object whose numbers
   are already fixed are deleted too, without asking the app.
2. Closed days and months whose rows are still held get their sums stored
   (a day and a month are closed once the app's calendar has left them).
3. Rows of days before the retention cutoff are deleted; in the same
   transaction their day and month sums are stored first if they are missing. A
   failure rolls back both, so a sum is stored before its rows are deleted, or
   neither happens.

A sum is only ever written when none exists for its period and never replaces
one, so a repeated or concurrent run cannot count anything twice, and a night
that was missed is made up by the next run (every step looks at all the days
that are due, not at yesterday). Day and month sums survive the deletion of an
account because they hold no person.

A failure in step 1 is reported but does not stop steps 2 and 3 of the same app.
"""

from __future__ import annotations

import datetime
import logging
from collections import Counter, defaultdict

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Count, Exists, OuterRef

from .models import (
    SUM_ALL_AREAS,
    SUM_KIND_DAY,
    SUM_KIND_MONTH,
    ActivityObjectFinal,
    ActivityOpening,
    ActivityVisit,
    ActivityVisitSum,
)
from .policy import find_activity_policy
from .visit_access import retention_cutoff_for
from .visit_days import add_months, app_today, month_start
from .visit_objects import never_opened_counts

logger = logging.getLogger(__name__)


def forget_visits(*, now: datetime.datetime | None = None) -> tuple[Counter, list[str]]:
    """Run all three steps for every app that has rows. Returns the counts and the failed app keys."""
    today = app_today(now)
    stats: Counter = Counter()
    failed: list[str] = []
    for app_key in _app_keys():
        # A failing ended-objects step (the app's own `ended_objects` or
        # `expected_people`) must not hold back the sums and the forgetting of the
        # same app, and one app must not stop the others.
        ok = _run_step(_fix_ended_objects, app_key, today, stats)
        ok = _run_step(_seal_and_forget, app_key, today, stats) and ok
        if not ok:
            failed.append(app_key)
    return stats, failed


def _run_step(step, app_key: str, today: datetime.date, stats: Counter) -> bool:
    try:
        step(app_key, today, stats)
    except Exception as exc:  # noqa: BLE001 - a failed step must not stop the next one
        # The text of an exception can quote a row; log the class only.
        logger.error("Activity forgetting failed for app %s (%s).", app_key, type(exc).__name__)
        return False
    return True


def _app_keys() -> list[str]:
    keys = set(ActivityVisit.objects.values_list("app_key", flat=True).distinct())
    keys |= set(ActivityOpening.objects.values_list("app_key", flat=True).distinct())
    return sorted(keys)


# -- step 1: ended objects ---------------------------------------------------


def _drop_openings_of_fixed(app_key: str) -> None:
    """Delete opening rows of objects whose numbers are fixed, whatever the app says.

    A recording or a taking over that ran at the moment an object was fixed can
    leave such a row behind.
    """
    fixed = ActivityObjectFinal.objects.filter(
        app_key=OuterRef("app_key"), content_type_id=OuterRef("content_type_id"), object_id=OuterRef("object_id")
    )
    ActivityOpening.objects.filter(app_key=app_key).filter(Exists(fixed)).delete()


def _fix_ended_objects(app_key: str, today: datetime.date, stats: Counter) -> None:
    _drop_openings_of_fixed(app_key)
    ended_objects = getattr(find_activity_policy(app_key), "ended_objects", None)
    if not callable(ended_objects):
        return
    by_type: dict[int, set[str]] = defaultdict(set)
    pairs = ActivityOpening.objects.filter(app_key=app_key).values_list("content_type_id", "object_id")
    for content_type_id, object_id in pairs.distinct():
        by_type[content_type_id].add(object_id)
    for content_type_id, object_ids in by_type.items():
        content_type = ContentType.objects.get_for_id(content_type_id)
        ended = {
            str(item)
            for item in ended_objects(
                app_key=app_key, content_type=content_type, object_ids=sorted(object_ids)
            )
            or ()
        } & object_ids
        for object_id in sorted(ended):
            if _fix_object(app_key, content_type, object_id, today):
                stats["objects_fixed"] += 1


def _fix_object(app_key: str, content_type, object_id: str, today: datetime.date) -> bool:
    with transaction.atomic():
        openings = ActivityOpening.objects.filter(
            app_key=app_key, content_type=content_type, object_id=object_id
        )
        if ActivityObjectFinal.objects.filter(
            app_key=app_key, content_type=content_type, object_id=object_id
        ).exists():
            openings.delete()
            return False
        openers = {str(user_id) for user_id in openings.values_list("user_id", flat=True)}
        never = never_opened_counts(
            app_key=app_key, content_type=content_type, opened_by_object={object_id: openers}
        )
        ActivityObjectFinal.objects.create(
            app_key=app_key,
            content_type=content_type,
            object_id=object_id,
            opened_people=len(openers),
            never_opened_people=never[object_id] if never is not None else None,
            fixed_on=today,
        )
        openings.delete()
    return True


# -- steps 2 and 3: sums, then forgetting ------------------------------------


def _write_sums(app_key: str, kind: str, period: datetime.date, first: datetime.date, last: datetime.date) -> None:
    """Store people per scope and per area for the days `first` to `last`, without any person."""
    rows = ActivityVisit.objects.filter(app_key=app_key, day__gte=first, day__lte=last)
    sums = [
        ActivityVisitSum(
            app_key=app_key,
            content_type_id=row["content_type_id"],
            object_id=row["object_id"],
            area=SUM_ALL_AREAS,
            kind=kind,
            period=period,
            people=row["n"],
        )
        for row in rows.values("content_type_id", "object_id").annotate(n=Count("user", distinct=True))
    ]
    sums += [
        ActivityVisitSum(
            app_key=app_key,
            content_type_id=row["content_type_id"],
            object_id=row["object_id"],
            area=row["area"],
            kind=kind,
            period=period,
            people=row["n"],
        )
        for row in rows.values("content_type_id", "object_id", "area").annotate(n=Count("user", distinct=True))
    ]
    # Never replace a stored sum: rows may be partly gone by now.
    ActivityVisitSum.objects.bulk_create(sums, ignore_conflicts=True)


def _ensure_day_sums(app_key: str, day: datetime.date, stats: Counter) -> None:
    if not ActivityVisitSum.objects.filter(app_key=app_key, kind=SUM_KIND_DAY, period=day).exists():
        _write_sums(app_key, SUM_KIND_DAY, day, day, day)
        stats["days_summed"] += 1


def _ensure_month_sums(app_key: str, month: datetime.date, stats: Counter) -> None:
    if not ActivityVisitSum.objects.filter(app_key=app_key, kind=SUM_KIND_MONTH, period=month).exists():
        _write_sums(app_key, SUM_KIND_MONTH, month, month, add_months(month, 1) - datetime.timedelta(days=1))
        stats["months_summed"] += 1


def _seal_and_forget(app_key: str, today: datetime.date, stats: Counter) -> None:
    cutoff = retention_cutoff_for(app_key, today)
    closed_days = set(
        ActivityVisit.objects.filter(app_key=app_key, day__lt=today).values_list("day", flat=True).distinct()
    )
    due_days = {day for day in closed_days if day < cutoff}
    held_days = closed_days - due_days

    # Days and months that stay: their sums are stored now. The days and months
    # that are about to be forgotten are handled together with their deletion.
    due_months = {month_start(day) for day in due_days}
    closed_months = {month for month in map(month_start, held_days) if month < month_start(today)}
    for day in sorted(held_days):
        with transaction.atomic():
            _ensure_day_sums(app_key, day, stats)
    for month in sorted(closed_months - due_months):
        with transaction.atomic():
            _ensure_month_sums(app_key, month, stats)

    for day in sorted(due_days):
        with transaction.atomic():
            _ensure_day_sums(app_key, day, stats)
            _ensure_month_sums(app_key, month_start(day), stats)
            deleted, _details = ActivityVisit.objects.filter(app_key=app_key, day=day).delete()
        stats["days_forgotten"] += 1
        stats["rows_deleted"] += deleted
