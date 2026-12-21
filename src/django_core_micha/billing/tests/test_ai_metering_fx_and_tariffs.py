from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from django_core_micha.billing.fx import FxError
from django_core_micha.billing.tests.fx_support import seed_fx_snapshot
from django_core_micha.billing.metering import reserve_ai_cost
from django_core_micha.billing.metering_settlement import settle_ai_reservation, reverse_ai_settlement
from django_core_micha.billing.services import grant_tokens

pytestmark = pytest.mark.django_db


def snapshot(now, revision, chf):
    return seed_fx_snapshot({"provider": "test", "base": "USD", "quote_date": now.date().isoformat(),
        "published_at": now.isoformat(), "effective_at": now.isoformat(), "revision": revision,
        "rates": {"CHF": chf, "EUR": "0.75"}}, now=now)[0]


def hold(user, reference, model, now):
    return reserve_ai_cost(user, reference=reference, purpose="test", model=model,
                           max_input_tokens=1, max_output_tokens=1, now=now)


def test_pinned_exchange_and_tariff_versions(settings):
    now = timezone.now()
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {
        "eur": {"input": "2000000", "output": "0", "currency": "EUR"},
        "usd": {"input": "2000000", "output": "0", "currency": "USD"}}
    user = get_user_model().objects.create_user(username="fx-meter")
    grant_tokens(user, 1000, reference="grant", purpose="test")
    first = snapshot(now, 1, "0.90")
    eur = hold(user, "eur", "eur", now)
    usd = hold(user, "usd", "usd", now)
    snapshot(now, 2, "0.75")
    settings.AI_MODEL_PRICES_USD_PER_MILLION["eur"]["input"] = "3000000"
    assert hold(user, "eur", "eur", now).pk == eur.pk
    assert settle_ai_reservation(user, "eur", input_tokens=1, output_tokens=0, now=now).actual_pico == 2400000000000
    assert settle_ai_reservation(user, "usd", input_tokens=1, output_tokens=0, now=now).actual_pico == 1800000000000
    assert eur.fx_snapshot_id == first.pk
    changed = hold(user, "new", "eur", now)
    assert changed.tariff_version != eur.tariff_version
    assert settle_ai_reservation(user, "new", input_tokens=1, output_tokens=0, now=now).actual_pico == 3000000000000
    reversal = reverse_ai_settlement(user, "eur", reason="failure", now=now)
    assert reversal.settlement.reservation.fx_snapshot_id == first.pk


def test_stale_foreign_but_native_chf_remains_available(settings):
    now = timezone.now()
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {c: {"input": "1", "output": "0", "currency": c} for c in ("CHF", "USD")}
    user = get_user_model().objects.create_user(username="stale-meter")
    grant_tokens(user, 1, reference="grant", purpose="test")
    snapshot(now, 1, "0.90")
    hold(user, "boundary", "USD", now + timedelta(hours=72))
    with pytest.raises(FxError, match="fx_quote_stale"):
        hold(user, "stale", "USD", now + timedelta(hours=72, microseconds=1))
    hold(user, "native", "CHF", now + timedelta(hours=73))
