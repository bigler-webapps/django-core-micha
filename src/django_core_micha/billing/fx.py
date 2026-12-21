"""Pinned USD-base exchange snapshots and pico-franc conversion."""
from datetime import timedelta

from django.utils import timezone

from .exact_conversion import convert_to_chf
from .models import FxRateSnapshot

MAX_QUOTE_AGE = timedelta(hours=72)
PICO = 10**12


class FxError(ValueError):
    """A stable FX validation or availability code."""


def pin_fx_snapshot(currency, *, now=None):
    if currency == "CHF":
        return None
    if currency not in ("USD", "EUR"):
        raise FxError("fx_currency_unsupported")
    now = now or timezone.now()
    snapshot = FxRateSnapshot.objects.filter(effective_at__lte=now, published_at__lte=now).order_by("-quote_date", "-revision", "-pk").first()
    if snapshot is None:
        raise FxError("fx_quote_missing")
    if now - snapshot.published_at > MAX_QUOTE_AGE:
        raise FxError("fx_quote_stale")
    if currency != "USD" and currency not in snapshot.rates:
        raise FxError("fx_currency_unsupported")
    return snapshot


def chf_pico(source_amount_decimal_string, currency, snapshot_rates):
    """Round once at 10^-12 CHF, then store an integer number of pico-CHF."""
    result = convert_to_chf(source_amount_decimal_string, currency, snapshot_rates)
    sign, digits, exponent = result.as_tuple()
    coefficient = int("".join(map(str, digits)))
    return (-coefficient if sign else coefficient) * 10 ** (exponent + 12)
