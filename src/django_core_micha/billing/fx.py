"""Immutable USD-base exchange snapshots and pico-franc conversion."""
import hashlib
import json
from datetime import date, datetime, timedelta, timezone as utc
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from .exact_conversion import convert_to_chf
from .models import FxRateSnapshot

MAX_QUOTE_AGE = timedelta(hours=72)
PICO = 10**12


class FxError(ValueError):
    """A stable FX validation or availability code."""


def _validated(payload, now):
    try:
        if not isinstance(payload, dict) or set(payload) != {"provider", "base", "quote_date", "published_at", "effective_at", "rates", "revision"}:
            raise ValueError
        provider, base, rates, revision = (payload[k] for k in ("provider", "base", "rates", "revision"))
        if not isinstance(provider, str) or not provider or len(provider) > 80 or base != "USD":
            raise ValueError
        if type(revision) is not int or revision <= 0 or revision > 2147483647:
            raise ValueError
        if not isinstance(payload["quote_date"], str):
            raise ValueError
        quote_date = date.fromisoformat(payload["quote_date"])
        def instant(value):
            if not isinstance(value, str):
                raise ValueError
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if result.utcoffset() != timedelta(0):
                raise ValueError
            return result.astimezone(utc.utc)
        published = instant(payload["published_at"])
        effective = instant(payload["effective_at"])
        if quote_date > published.date() or published > now or not isinstance(rates, dict) or "CHF" not in rates:
            raise ValueError
        for key, value in rates.items():
            if not isinstance(key, str) or len(key) != 3 or not key.isascii() or not key.isupper() or not isinstance(value, str):
                raise ValueError
            number = Decimal(value)
            if not number.is_finite() or number <= 0:
                raise ValueError
        if "USD" in rates and Decimal(rates["USD"]) != 1:
            raise ValueError
        normalized = dict(provider=provider, base=base, quote_date=quote_date.isoformat(),
                          published_at=published.isoformat(), effective_at=effective.isoformat(),
                          rates=rates, revision=revision)
        identity = hashlib.sha256(json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()
        return normalized, identity, quote_date, published, effective
    except (ValueError, TypeError, KeyError, InvalidOperation, OverflowError) as exc:
        raise FxError("fx_snapshot_invalid") from exc


def accept_fx_snapshot(payload, *, now=None):
    """Accept a supplied revision once; replay never changes its publication age."""
    now = now or timezone.now()
    data, identity, day, published, effective = _validated(payload, now)
    with transaction.atomic():
        # Serialise all revisions for one scope, including the first import.
        if connection.vendor == "postgresql":
            digest = hashlib.sha256(f'{data["provider"]}\0{day.isoformat()}'.encode()).digest()
            lock_id = int.from_bytes(digest[:8], "big", signed=True)
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_id])
        scope = FxRateSnapshot.objects.filter(provider=data["provider"], quote_date=day)
        existing = scope.filter(revision=data["revision"]).first()
        if existing:
            if existing.content_id != identity:
                raise FxError("fx_conflicting_revision")
            return existing, False
        if scope.filter(revision__gt=data["revision"]).exists():
            raise FxError("fx_revision_regressed")
        try:
            with transaction.atomic():
                row = FxRateSnapshot.objects.create(provider=data["provider"], base=data["base"], quote_date=day,
                    published_at=published, effective_at=effective, rates=data["rates"], revision=data["revision"], content_id=identity)
            return row, True
        except IntegrityError:
            existing = scope.filter(revision=data["revision"]).first()
            if existing and existing.content_id == identity:
                return existing, False
            if existing:
                raise FxError("fx_conflicting_revision")
            raise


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
