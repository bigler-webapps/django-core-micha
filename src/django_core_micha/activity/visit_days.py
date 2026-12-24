"""Days and months of the activity counting.

Every day, week and month follows the time zone of the app (`settings.TIME_ZONE`),
never the zone activated for a request and never UTC. The counting works on plain
calendar dates, so a change of the clock or midnight cannot split or merge a day.
"""

from __future__ import annotations

import calendar
import datetime

from django.utils import timezone

RETENTION_CEILING_MONTHS = 3
MAX_APP_DAYS = 366


def app_today(now: datetime.datetime | None = None) -> datetime.date:
    """The calendar date in the time zone of the app."""
    moment = now if now is not None else timezone.now()
    return timezone.localtime(moment, timezone.get_default_timezone()).date()


def month_start(day: datetime.date) -> datetime.date:
    return day.replace(day=1)


def add_months(day: datetime.date, months: int) -> datetime.date:
    """Move by whole calendar months; the day of month is clamped to the target month."""
    index = day.year * 12 + (day.month - 1) + months
    year, month_index = divmod(index, 12)
    last_day = calendar.monthrange(year, month_index + 1)[1]
    return datetime.date(year, month_index + 1, min(day.day, last_day))


def last_months(today: datetime.date, count: int) -> list[datetime.date]:
    """The first days of the `count` months ending with the running month, oldest first."""
    current = month_start(today)
    return [add_months(current, -offset) for offset in range(count - 1, -1, -1)]


def retention_cutoff(*, today: datetime.date, app_days: int | None) -> datetime.date:
    """Rows of days before the returned date are forgotten.

    The ceiling is three months. The app can choose fewer days, never more. The
    cutoff never passes the first day of the running month: the sum of a month
    needs all of its rows, so rows of the running month are kept until it is over.
    """
    cutoff = add_months(today, -RETENTION_CEILING_MONTHS)
    if app_days is not None:
        # Clamped so that a huge value cannot overflow a date; the ceiling above then wins.
        days = min(max(0, int(app_days)), MAX_APP_DAYS)
        cutoff = max(cutoff, today - datetime.timedelta(days=days))
    return min(cutoff, month_start(today))
