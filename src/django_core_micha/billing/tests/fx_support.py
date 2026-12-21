"""Test seeding of FX snapshots (the removed BCO push acceptor, without its delivery path)."""
import hashlib
import json
from datetime import date, datetime, timedelta, timezone as utc

from django.db import IntegrityError, transaction
from django.utils import timezone

from django_core_micha.billing.fx import FxError
from django_core_micha.billing.models import FxRateSnapshot


def seed_fx_snapshot(payload, *, now=None):
    """Record a supplied FX revision once; returns ``(row, created)``."""
    now = now or timezone.now()
    try:
        provider, base, rates, revision = (payload[k] for k in ("provider", "base", "rates", "revision"))
        if base != "USD" or type(revision) is not int or revision <= 0 or "CHF" not in rates:
            raise ValueError
        quote_date = date.fromisoformat(payload["quote_date"])
        published = datetime.fromisoformat(payload["published_at"].replace("Z", "+00:00")).astimezone(utc.utc)
        effective = datetime.fromisoformat(payload["effective_at"].replace("Z", "+00:00")).astimezone(utc.utc)
        if quote_date > published.date() or published > now:
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise FxError("fx_snapshot_invalid") from exc
    identity = hashlib.sha256(json.dumps({**payload, "quote_date": quote_date.isoformat()}, sort_keys=True,
                                         separators=(",", ":"), default=str).encode()).hexdigest()
    scope = FxRateSnapshot.objects.filter(provider=provider, quote_date=quote_date)
    existing = scope.filter(revision=revision).first()
    if existing:
        if existing.content_id != identity:
            raise FxError("fx_conflicting_revision")
        return existing, False
    if scope.filter(revision__gt=revision).exists():
        raise FxError("fx_revision_regressed")
    try:
        with transaction.atomic():
            row = FxRateSnapshot.objects.create(provider=provider, base=base, quote_date=quote_date,
                published_at=published, effective_at=effective, rates=rates, revision=revision, content_id=identity)
        return row, True
    except IntegrityError:
        raise
