"""People per day, per month and per area for one scope (DCM-ACT-2, F06 and F07).

Only numbers leave this module. A day or a month that has been summed
(`ActivityVisitSum`) is read from its sum; every other day or month is counted
from the rows that still carry a person. "People in a span" (distinct over many
days) can only be counted from rows, so it is `None` when a day of the span has its
sums stored while its rows are gone (decided from the data, not from the policy).

The counting is the counting of the app: the first counted day is the first day
the app recorded any visit (rows or day sums), the same for every scope. Days
before it are missing (`None`); from then on a day without anybody is `0`, also
in a scope nobody has opened yet.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass

from django.db.models import Count, Min
from django.db.models.functions import TruncMonth
from django.utils import timezone

from .models import (
    SUM_ALL_AREAS,
    SUM_KIND_DAY,
    SUM_KIND_MONTH,
    ActivityVisit,
    ActivityVisitSum,
)
from .services import ActivityValidationError
from .visit_access import declared_areas, require_visit_reader
from .visit_days import app_today, last_months, month_start

SPAN_CHOICES = (7, 30)
YEAR_MONTHS = 12


@dataclass(frozen=True)
class _Scope:
    app_key: str
    content_type: object
    object_id: str

    def visits(self):
        return ActivityVisit.objects.filter(
            app_key=self.app_key, content_type=self.content_type, object_id=self.object_id
        )

    def sums(self, kind: str):
        return ActivityVisitSum.objects.filter(
            app_key=self.app_key, content_type=self.content_type, object_id=self.object_id, kind=kind
        )


def clean_span(days) -> int:
    try:
        value = int(days)
    except (TypeError, ValueError) as exc:
        raise ActivityValidationError(f"days must be one of {list(SPAN_CHOICES)}.") from exc
    if value not in SPAN_CHOICES:
        raise ActivityValidationError(f"days must be one of {list(SPAN_CHOICES)}.")
    return value


def _earliest_row(app_key: str) -> datetime.date | None:
    """The day of the oldest visit row still held for the app (any scope)."""
    return ActivityVisit.objects.filter(app_key=app_key).aggregate(v=Min("day"))["v"]


def _first_day(app_key: str, earliest_row: datetime.date | None) -> datetime.date | None:
    """The first day the app counted anything (any scope); the same for every scope of the app."""
    first_sum = ActivityVisitSum.objects.filter(app_key=app_key, kind=SUM_KIND_DAY).aggregate(v=Min("period"))["v"]
    found = [value for value in (earliest_row, first_sum) if value is not None]
    return min(found) if found else None


def _rows_complete(app_key: str, start: datetime.date, end: datetime.date, earliest_row) -> bool:
    """True when no day of the span has a stored sum while its rows are gone.

    Rows are deleted whole days, oldest first, and the day sum is stored before.
    So a day sum inside the span that is older than the oldest remaining row
    (any sum, when no row is left) marks a day whose rows are missing.
    """
    gone = ActivityVisitSum.objects.filter(app_key=app_key, kind=SUM_KIND_DAY, period__gte=start, period__lte=end)
    if earliest_row is not None:
        gone = gone.filter(period__lt=earliest_row)
    return not gone.exists()


def _people_in_span(scope: _Scope, start: datetime.date, end: datetime.date, *, by_area: bool):
    rows = scope.visits().filter(day__gte=start, day__lte=end)
    if by_area:
        return {
            row["area"]: row["n"]
            for row in rows.values("area").annotate(n=Count("user", distinct=True))
        }
    return rows.aggregate(n=Count("user", distinct=True))["n"]


def _per_day(scope: _Scope, since: datetime.date) -> dict[datetime.date, int]:
    """People per day for the whole scope: the sum of a summed day, else counted from rows."""
    counted = {
        row["day"]: row["n"]
        for row in scope.visits().filter(day__gte=since).values("day").annotate(n=Count("user", distinct=True))
    }
    summed = dict(
        scope.sums(SUM_KIND_DAY)
        .filter(area=SUM_ALL_AREAS, period__gte=since)
        .values_list("period", "people")
    )
    return {**counted, **summed}


def _span_block(*, scope, start, end, first_day, earliest_row, per_day) -> dict:
    days = []
    day = start
    while day <= end:
        counted = first_day is not None and day >= first_day
        days.append({"day": day.isoformat(), "people": per_day.get(day, 0) if counted else None})
        day += datetime.timedelta(days=1)
    held = first_day is not None and _rows_complete(scope.app_key, start, end, earliest_row)
    return {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "people": _people_in_span(scope, start, end, by_area=False) if held else None,
        "per_day": days,
    }


def _per_month(scope: _Scope, months: list[datetime.date], *, by_area: bool) -> dict[str, dict]:
    """area ("" for the whole scope) -> month -> people; a summed month is read from its sum."""
    grouping = ("area", "month") if by_area else ("month",)
    counted: dict[str, dict] = {}
    rows = (
        scope.visits()
        .filter(day__gte=months[0])
        .annotate(month=TruncMonth("day"))
        .values(*grouping)
        .annotate(n=Count("user", distinct=True))
    )
    for row in rows:
        counted.setdefault(row["area"] if by_area else SUM_ALL_AREAS, {})[row["month"]] = row["n"]
    summed = scope.sums(SUM_KIND_MONTH).filter(period__in=months)
    summed = summed.exclude(area=SUM_ALL_AREAS) if by_area else summed.filter(area=SUM_ALL_AREAS)
    for area, period, people in summed.values_list("area", "period", "people"):
        counted.setdefault(area, {})[period] = people
    return counted


def _month_series(by_month: dict, months, first_day) -> list[int | None]:
    first_month = month_start(first_day) if first_day is not None else None
    return [
        by_month.get(month, 0) if first_month is not None and month >= first_month else None
        for month in months
    ]


def _average(values) -> float | None:
    counted = [value for value in values if value is not None]
    return round(sum(counted) / len(counted), 2) if counted else None


def scope_numbers(*, actor, app_key: str, content_type_label: str, object_id, days) -> dict:
    """The numbers of one scope: the last `days` days, the span before, the last twelve months."""
    span = clean_span(days)
    content_type, object_id = require_visit_reader(
        actor=actor, app_key=app_key, content_type_label=content_type_label, object_id=object_id
    )
    scope = _Scope(app_key, content_type, object_id)
    today = app_today()
    start = today - datetime.timedelta(days=span - 1)
    previous_start = start - datetime.timedelta(days=span)
    previous_end = start - datetime.timedelta(days=1)
    earliest_row = _earliest_row(app_key)
    first_day = _first_day(app_key, earliest_row)
    per_day = _per_day(scope, previous_start)

    current = _span_block(
        scope=scope, start=start, end=today, first_day=first_day, earliest_row=earliest_row, per_day=per_day
    )
    previous = None
    if first_day is not None and first_day <= previous_start:
        previous = _span_block(
            scope=scope,
            start=previous_start,
            end=previous_end,
            first_day=first_day,
            earliest_row=earliest_row,
            per_day=per_day,
        )

    months = last_months(today, YEAR_MONTHS)
    values = _month_series(_per_month(scope, months, by_area=False).get(SUM_ALL_AREAS, {}), months, first_day)
    return {
        "days": span,
        "timezone": timezone.get_default_timezone_name(),
        "today": today.isoformat(),
        "first_day": first_day.isoformat() if first_day else None,
        "current": current,
        "previous": previous,
        "months": [
            {"month": month.isoformat(), "people": value, "partial": month == month_start(today)}
            for month, value in zip(months, values)
        ],
        "month_average": _average(values),
    }


def _rank(value) -> float:
    """Sort key for "most used first"; a missing value comes last."""
    return -value if value is not None else 1


def area_numbers(*, actor, app_key: str, content_type_label: str, object_id, days) -> dict:
    """Per declared area: the people of the last `days` days and the average per month of the year."""
    span = clean_span(days)
    content_type, object_id = require_visit_reader(
        actor=actor, app_key=app_key, content_type_label=content_type_label, object_id=object_id
    )
    areas = declared_areas(app_key, required=False)
    scope = _Scope(app_key, content_type, object_id)
    today = app_today()
    start = today - datetime.timedelta(days=span - 1)
    earliest_row = _earliest_row(app_key)
    first_day = _first_day(app_key, earliest_row)
    held = first_day is not None and _rows_complete(app_key, start, today, earliest_row)
    people_by_area = _people_in_span(scope, start, today, by_area=True) if held else None

    months = last_months(today, YEAR_MONTHS)
    monthly = _per_month(scope, months, by_area=True)
    rows = []
    for key, name in areas.items():
        average = _average(_month_series(monthly.get(key, {}), months, first_day))
        rows.append(
            {
                "area": key,
                "name": name,
                "people": people_by_area.get(key, 0) if people_by_area is not None else None,
                "year_average_per_month": average,
            }
        )
    rows.sort(key=lambda row: (_rank(row["people"]), _rank(row["year_average_per_month"]), row["area"]))
    return {
        "days": span,
        "from": start.isoformat(),
        "to": today.isoformat(),
        "first_day": first_day.isoformat() if first_day else None,
        "areas": rows,
    }
