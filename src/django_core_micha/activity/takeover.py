"""Taking over what an app knew before the counting began (DCM-ACT-2, F14).

Server-side interface for the app (a data migration, a management command). Both
functions can be called again with the same input and then change nothing.
Neither writes a visit row or a sum, so the counting over time does not start
earlier: only the question "has this person opened this object" and the fixed
numbers of ended objects are filled.
"""

from __future__ import annotations

import datetime
from collections.abc import Iterable

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .models import ActivityObjectFinal, ActivityOpening
from .services import ActivityValidationError, _resolve_content_type
from .visit_access import clean_object_id
from .visit_days import app_today


def _as_day(value) -> datetime.date:
    if isinstance(value, datetime.datetime):
        if timezone.is_naive(value):
            raise ActivityValidationError("first opened must be a date or an aware datetime.")
        return timezone.localtime(value, timezone.get_default_timezone()).date()
    if isinstance(value, datetime.date):
        return value
    raise ActivityValidationError("first opened must be a date.")


def take_over_openings(
    *, app_key: str, content_type_label: str, object_id, openings: Iterable[tuple[object, object]]
) -> dict[str, int]:
    """Hand over who opened an object before, as `(user_pk, first_opened_on)` pairs.

    A person already known for the object keeps the earlier of the two dates.
    People without an account are skipped. An object whose numbers are already
    fixed takes nothing. Returns counts only: `created`, `earlier`, `skipped`.
    """
    content_type = _resolve_content_type(content_type_label=content_type_label)
    object_id = clean_object_id(object_id)
    handed = {}
    for user_pk, first_opened in openings:
        day = _as_day(first_opened)
        key = str(user_pk)
        handed[key] = min(day, handed[key]) if key in handed else day

    counts = {"created": 0, "earlier": 0, "skipped": 0}
    with transaction.atomic():
        if ActivityObjectFinal.objects.filter(
            app_key=app_key, content_type=content_type, object_id=object_id
        ).exists():
            counts["skipped"] = len(handed)
            return counts
        users = {
            str(pk): pk for pk in get_user_model().objects.filter(pk__in=list(handed)).values_list("pk", flat=True)
        }
        existing = {
            str(row.user_id): row
            for row in ActivityOpening.objects.filter(
                app_key=app_key, content_type=content_type, object_id=object_id
            )
        }
        new_rows, earlier_rows = [], []
        for key, day in handed.items():
            if key not in users:
                counts["skipped"] += 1
            elif key not in existing:
                new_rows.append(
                    ActivityOpening(
                        app_key=app_key,
                        content_type=content_type,
                        object_id=object_id,
                        user_id=users[key],
                        first_day=day,
                    )
                )
            elif day < existing[key].first_day:
                existing[key].first_day = day
                earlier_rows.append(existing[key])
        ActivityOpening.objects.bulk_create(new_rows, ignore_conflicts=True)
        ActivityOpening.objects.bulk_update(earlier_rows, ["first_day"])
        counts["created"] = len(new_rows)
        counts["earlier"] = len(earlier_rows)
    return counts


def take_over_final_numbers(
    *,
    app_key: str,
    content_type_label: str,
    object_id,
    opened_people: int,
    never_opened_people: int | None = None,
) -> bool:
    """Hand over the two fixed numbers of an object that has ended.

    Returns False and changes nothing when numbers are already fixed for the
    object. Any rows that say who opened the object are deleted, as when the
    nightly command fixes an object.
    """
    content_type = _resolve_content_type(content_type_label=content_type_label)
    object_id = clean_object_id(object_id)
    if opened_people < 0 or (never_opened_people is not None and never_opened_people < 0):
        raise ActivityValidationError("The numbers cannot be negative.")
    with transaction.atomic():
        _row, created = ActivityObjectFinal.objects.get_or_create(
            app_key=app_key,
            content_type=content_type,
            object_id=object_id,
            defaults={
                "opened_people": opened_people,
                "never_opened_people": never_opened_people,
                "fixed_on": app_today(),
            },
        )
        if created:
            ActivityOpening.objects.filter(
                app_key=app_key, content_type=content_type, object_id=object_id
            ).delete()
    return created
