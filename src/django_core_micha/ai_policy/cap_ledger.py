"""Monthly USD cap ledger of free calls, per user, app and calendar month (USD micros).

The month is the calendar month in the server's TIME_ZONE, as in the assistant's period window.
Callers hold the user's row lock (see ``ai_guard``), which serialises every change of one ledger row.
"""

from decimal import ROUND_FLOOR, Decimal

from django.db.models import F
from django.utils import timezone

from .models import AIUsageCapLedger

MICROS = 1_000_000


def month_start(now=None):
    """First day of the current local calendar month."""
    return timezone.localtime(now or timezone.now()).date().replace(day=1)


def cap_micros(cap_usd):
    return int((Decimal(str(cap_usd)) * MICROS).to_integral_value(rounding=ROUND_FLOOR))


def usd_from_micros(micros):
    return float(Decimal(micros) / MICROS)


def used_micros(user, app, month):
    """Settled plus open reservations of free calls."""
    row = AIUsageCapLedger.objects.filter(user=user, app=app, month=month).first()
    return row.settled_micros + row.reserved_micros if row else 0


def hold(user, app, month, micros, *, cap):
    """Add an open reservation; return False (nothing written) when the cap does not cover it."""
    row, _ = AIUsageCapLedger.objects.select_for_update().get_or_create(user=user, app=app, month=month)
    used = row.settled_micros + row.reserved_micros
    if cap <= 0 or used >= cap or used + micros > cap:
        return False
    AIUsageCapLedger.objects.filter(pk=row.pk).update(reserved_micros=F("reserved_micros") + micros)
    return True


def settle(user, app, month, *, reserved, actual):
    """Replace an open reservation by the settled amount (an overrun is counted in full)."""
    row, _ = AIUsageCapLedger.objects.select_for_update().get_or_create(user=user, app=app, month=month)
    AIUsageCapLedger.objects.filter(pk=row.pk).update(
        reserved_micros=max(0, row.reserved_micros - reserved), settled_micros=F("settled_micros") + actual)


def drop(user, app, month, *, reserved):
    row, _ = AIUsageCapLedger.objects.select_for_update().get_or_create(user=user, app=app, month=month)
    AIUsageCapLedger.objects.filter(pk=row.pk).update(reserved_micros=max(0, row.reserved_micros - reserved))
