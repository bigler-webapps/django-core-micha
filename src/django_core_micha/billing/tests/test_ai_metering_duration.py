import hashlib
import json
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.billing import operator, views
from django_core_micha.billing.fx import accept_fx_snapshot
from django_core_micha.billing.metering import (MeteringError, TOKEN_PICO, _fingerprint,
    ai_balance, reconcile_ai_reservations, release_ai_reservation, reserve_ai_cost, reserve_ai_duration)
from django_core_micha.billing.metering_prices import UnpricedRoute
from django_core_micha.billing.metering_settlement import (
    reverse_ai_settlement, settle_ai_duration, settle_ai_reservation)
from django_core_micha.billing.models import AICostRecord, AIReservation, AISettlement, TeamPackage, TokenAccount, TokenEntry
from django_core_micha.billing.services import InsufficientTokens, grant_tokens, record_ai_call

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {
        "speech": {"unit": "audio_second", "price_per_audio_second": "0.001", "currency": "CHF"},
        "token": {"input": "1", "output": "2", "currency": "CHF"},
    }
    user = get_user_model().objects.create_user(username="duration")
    grant_tokens(user, 100, reference="initial", purpose="test")
    return user


def reserve(owner, reference="speech-1", seconds="10", **kwargs):
    return reserve_ai_duration(owner, reference=reference, purpose="transcription", model="speech",
                               max_audio_seconds=seconds, **kwargs)


@pytest.mark.parametrize("seconds,charged,overrun", [("3.5", 3500000000, 0),
    (10, 10000000000, 0), ("12", 10000000000, 2000000000)])
def test_duration_bound_and_unused_capacity(owner, seconds, charged, overrun):
    hold = reserve(owner)
    assert hold.reserved_pico == TOKEN_PICO
    assert hold.pinned_rates == {"unit": "audio_second", "audio_second": "0.001"}
    assert ai_balance(owner)["open_holds_chf"] == "0.01"
    result = settle_ai_duration(owner, hold.reference, audio_seconds=seconds)
    assert result.actual_pico == charged + overrun
    assert result.charged_pico == charged and result.overrun_pico == overrun
    assert result.usage == {"unit": "audio_second", "audio_seconds": str(seconds)}
    assert ai_balance(owner)["open_holds_chf"] == "0"
    assert Decimal(ai_balance(owner)["spendable_chf"]) == 1 - Decimal(charged) / 10**12


def test_provider_observation_and_duplicate_identity(owner):
    reserve(owner)
    result = settle_ai_duration(owner, "speech-1", audio_seconds="3.500", provider_audio_seconds="99.0")
    assert result.usage == {"unit": "audio_second", "audio_seconds": "3.5", "provider_audio_seconds": "99"}
    assert result.actual_pico == result.charged_pico == 3500000000
    for provider in (None, "100"):
        again = settle_ai_duration(owner, "speech-1", audio_seconds=Decimal("3.50"), provider_audio_seconds=provider)
        assert again.pk == result.pk and again.usage == result.usage
    with pytest.raises(MeteringError, match="^ai_usage_conflict$"):
        settle_ai_duration(owner, "speech-1", audio_seconds="3.6")
    assert AISettlement.objects.count() == 1
    assert ai_balance(owner)["fractional_carry_chf"] == "0.0035"


def test_submillisecond_duration_charges_full_precision(settings, owner):
    hold = reserve(owner)
    result = settle_ai_duration(owner, hold.reference, audio_seconds="1.0004")
    assert result.actual_pico == result.charged_pico == 1000400000
    assert result.overrun_pico == 0
    assert result.usage == {"unit": "audio_second", "audio_seconds": "1.0004"}
    assert Decimal(ai_balance(owner)["settled_chf"]) == Decimal("0.0010004")

    settings.AI_MODEL_PRICES_USD_PER_MILLION["speech"]["currency"] = "USD"
    row = record_ai_call(user=owner, provider="test", model="speech", purpose="transcription",
                         audio_seconds="1.0004", reference=hold.reference)
    assert row is not None
    row.refresh_from_db()
    assert row.audio_seconds == Decimal("1.000")
    assert row.cost_usd_micros == 1000
    result.refresh_from_db()
    assert result.charged_pico == 1000400000


@pytest.mark.parametrize("bad", [True, 1.2, "NaN", Decimal("Infinity"), -1])
def test_invalid_measured_or_provider_seconds_has_no_effect(owner, bad):
    reserve(owner)
    for usage in ({"audio_seconds": bad}, {"audio_seconds": "1", "provider_audio_seconds": bad}):
        with pytest.raises(ValueError, match="^invalid_usage$"):
            settle_ai_duration(owner, "speech-1", **usage)
    assert not AISettlement.objects.exists()
    assert ai_balance(owner)["fractional_carry_chf"] == "0"


def test_carry_accumulates_and_reversal_is_once(owner):
    reserve(owner, "a"); a = settle_ai_duration(owner, "a", audio_seconds="4")
    assert a.tokens_debited == 0 and a.carry_after_pico == 4000000000
    reserve(owner, "b"); b = settle_ai_duration(owner, "b", audio_seconds="9")
    assert b.tokens_debited == 1 and b.carry_after_pico == 3000000000
    reversal = reverse_ai_settlement(owner, "a", reason="failed")
    assert reversal.tokens_restored == 1 and reversal.carry_after_pico == 9000000000
    assert reverse_ai_settlement(owner, "a", reason="retry").pk == reversal.pk
    reverse_ai_settlement(owner, "b", reason="failed")
    assert ai_balance(owner)["settled_chf"] == ai_balance(owner)["fractional_carry_chf"] == "0"
    assert ai_balance(owner)["tokens"] == 100


def test_reconcile_release_and_account_deletion(owner):
    hold = reserve(owner)
    later = hold.hold_expires_at + timedelta(seconds=1)
    assert reconcile_ai_reservations(now=later, owner=owner) == [(hold.account_id, hold.reference)]
    assert reconcile_ai_reservations(now=later, owner=owner) == []
    assert ai_balance(owner)["open_holds_chf"] == "0.01"
    released = release_ai_reservation(owner, hold.reference, reason="failed")
    assert release_ai_reservation(owner, hold.reference, reason="retry").pk == released.pk
    assert ai_balance(owner)["open_holds_chf"] == "0"
    with pytest.raises(MeteringError, match="^reservation_released$"):
        settle_ai_duration(owner, hold.reference, audio_seconds=1)
    other = reserve(owner, "uncertain")
    reconcile_ai_reservations(now=other.hold_expires_at + timedelta(seconds=1), owner=owner)
    settle_ai_duration(owner, "uncertain", audio_seconds=1)
    reverse_ai_settlement(owner, "uncertain", reason="test")
    TokenAccount.objects.get(pk=hold.account_id).delete()
    assert not AIReservation.objects.exists() and not AISettlement.objects.exists()
    assert not TokenEntry.objects.exists()


def test_retry_keeps_tariff_and_fx(settings, owner):
    now = timezone.now()
    row = settings.AI_MODEL_PRICES_USD_PER_MILLION["speech"]
    row.update(currency="USD", version="first")
    def snapshot(revision, chf):
        return accept_fx_snapshot({"provider": "duration", "base": "USD", "quote_date": now.date().isoformat(),
            "published_at": now.isoformat(), "effective_at": now.isoformat(), "revision": revision,
            "rates": {"CHF": chf, "EUR": "0.75"}}, now=now)[0]
    first = snapshot(1, "0.9")
    hold = reserve(owner, seconds="10.00", now=now)
    snapshot(2, "0.8")
    row.update(price_per_audio_second="0.002", version="second")
    assert reserve(owner, seconds=10, now=now).pk == hold.pk
    fresh = reserve(owner, "new", now=now)
    assert fresh.tariff_version == "second" and fresh.fx_snapshot_id != first.pk
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {}
    assert reserve(owner, seconds=Decimal("10"), now=now + timedelta(days=10)).pk == hold.pk
    result = settle_ai_duration(owner, hold.reference, audio_seconds="2", now=now)
    assert result.actual_pico == 1800000000 and result.reservation.fx_snapshot_id == first.pk


@pytest.mark.parametrize("row", [None, {"unit": "audio_second"},
    {"unit": "audio_second", "price_per_audio_second": "-1"}, {"input": "1", "output": "1"}])
def test_unpriced_duration_refused(settings, owner, row):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {} if row is None else {"speech": row}
    with pytest.raises(UnpricedRoute, match="^unpriced_route$"):
        reserve(owner)
    assert not AIReservation.objects.exists()


def test_explicit_zero_price_needs_no_credit(settings, owner):
    user = get_user_model().objects.create_user(username="free-duration")
    settings.AI_MODEL_PRICES_USD_PER_MILLION["speech"]["price_per_audio_second"] = "0"
    hold = reserve(user)
    assert hold.reserved_pico == 0
    result = settle_ai_duration(user, hold.reference, audio_seconds="1000", provider_audio_seconds=0)
    assert result.actual_pico == result.charged_pico == result.overrun_pico == result.tokens_debited == 0
    assert ai_balance(user)["fractional_carry_chf"] == "0"


def test_unit_mismatch_before_ledger_effect(owner):
    reserve(owner)
    token = reserve_ai_cost(owner, reference="token-1", purpose="chat", model="token", max_input_tokens=1, max_output_tokens=1)
    assert token.request_fingerprint == _fingerprint(["chat", "token", "", 1, 1, "expiration_first"])
    for ref, settle, usage in (("speech-1", settle_ai_reservation, {"input_tokens": 1, "output_tokens": 1}),
                               ("token-1", settle_ai_duration, {"audio_seconds": 1})):
        with pytest.raises(MeteringError, match="^ai_unit_mismatch$"):
            settle(owner, ref, **usage)
    assert not AISettlement.objects.exists() and not TokenEntry.objects.filter(kind="debit").exists()
    assert ai_balance(owner)["fractional_carry_chf"] == "0"
    settle_ai_duration(owner, "speech-1", audio_seconds=0)
    with pytest.raises(MeteringError, match="^ai_unit_mismatch$"):
        settle_ai_reservation(owner, "speech-1", input_tokens=0, output_tokens=0)
    with pytest.raises(MeteringError, match="^ai_reservation_reference_reused$"):
        reserve_ai_cost(owner, reference="speech-1", purpose="transcription", model="speech",
            max_input_tokens="audio_second", max_output_tokens="10")


@pytest.mark.parametrize("bad", [None, 0, False, 1.2, "NaN", "-1"])
def test_invalid_duration_reservation_bound(owner, bad):
    with pytest.raises(UnpricedRoute, match="^unbounded_cost$"):
        reserve(owner, seconds=bad)
    assert not AIReservation.objects.exists()


@pytest.mark.parametrize("duration_first", [True, False])
def test_same_reference_cannot_cross_units(settings, owner, duration_first):
    def token_hold():
        return reserve_ai_cost(owner, reference="speech-1", purpose="transcription", model="speech",
                               max_input_tokens=10, max_output_tokens=1)
    if duration_first:
        reserve(owner)
        settings.AI_MODEL_PRICES_USD_PER_MILLION["speech"] = {"input": "1", "output": "1", "currency": "CHF"}
        next_hold = token_hold
    else:
        settings.AI_MODEL_PRICES_USD_PER_MILLION["speech"] = {"input": "1", "output": "1", "currency": "CHF"}
        token_hold()
        settings.AI_MODEL_PRICES_USD_PER_MILLION["speech"] = {"unit": "audio_second", "price_per_audio_second": "0.001"}
        next_hold = lambda: reserve(owner)
    with pytest.raises(MeteringError, match="^ai_reservation_reference_reused$"):
        next_hold()


def test_duration_row_cannot_reserve_tokens(owner):
    with pytest.raises(UnpricedRoute, match="^unpriced_route$"):
        reserve_ai_cost(owner, reference="speech", purpose="chat", model="speech", max_input_tokens=1, max_output_tokens=1)


def test_duration_team_context_refusal(settings, owner):
    now = timezone.now()
    team = TeamPackage.objects.create(owner=owner, plan_key="team", seats=1, starts_at=now,
        ends_at=now + timedelta(days=2), stripe_ref="duration-team")
    settings.DCM_BILLING_TEAM_CONTEXT = lambda request: None
    with pytest.raises(MeteringError, match="^team_context_required$"):
        reserve(team)


def test_trial_first_and_expiry(owner):
    TokenEntry.objects.filter(account__user=owner).update(remaining=0)
    now = timezone.now()
    code = grant_tokens(owner, 1, expires_at=now + timedelta(days=1), reference="code", purpose="benefit_code")
    trial = grant_tokens(owner, 1, reference="trial", purpose="trial")
    reserve(owner, precedence="trial_first")
    result = settle_ai_duration(owner, "speech-1", audio_seconds=10)
    trial.refresh_from_db(); code.refresh_from_db()
    assert result.tokens_debited == 1 and trial.remaining == 0 and code.remaining == 1
    code.expires_at = now + timedelta(minutes=30); code.save(update_fields=("expires_at",))
    with pytest.raises(InsufficientTokens):
        reserve(owner, "short-expiry", now=now)
    code.expires_at = now + timedelta(hours=2); code.save(update_fields=("expires_at",))
    reserve(owner, "later", now=now)
    expired = settle_ai_duration(owner, "later", audio_seconds=10, now=now + timedelta(hours=3))
    assert expired.charged_pico == 0 and expired.overrun_pico == TOKEN_PICO


def test_duration_allowance_uses_same_charge_bound(owner):
    policy = SimpleNamespace(internal_usage=False, monthly_tokens=1, request_chf=None, monthly_chf=None)
    with patch("django_core_micha.billing.effective_usage.managed_policy", return_value=policy):
        hold = reserve(owner, seconds=20)
    assert hold.allowance_pico == TOKEN_PICO
    result = settle_ai_duration(owner, hold.reference, audio_seconds=25)
    assert result.allowance_pico == result.charged_pico == TOKEN_PICO
    assert result.overrun_pico == 5000000000


def test_duration_cost_records_and_reports(settings, owner):
    settings.DCM_BILLING_APP = "duration-app"
    settings.AI_MODEL_PRICES_USD_PER_MILLION["speech"]["currency"] = "USD"
    def record(reference, seconds, model="speech"):
        return record_ai_call(user=owner, provider="test", model=model, audio_seconds=seconds,
            input_tokens=100, output_tokens=200, cache_tokens=300, purpose="transcription",
            reference=reference, source_id="speech-source")
    a = record("a", "1.250")
    assert a is not None and a.unit == "audio_second" and a.audio_seconds == Decimal("1.250")
    assert (a.input_tokens, a.output_tokens, a.cache_tokens, a.cache_read_tokens, a.cache_write_tokens) == (0, 0, 0, 0, 0)
    assert a.cost_usd_micros == 1250 and a.settlement_status == "not_required"
    assert record("a", Decimal("1.25")).pk == a.pk
    assert record("a", "1.5") is None
    assert record_ai_call(user=owner, provider="test", model="speech", purpose="transcription", reference="a",
        source_id="speech-source", input_tokens=1, usage_reported=False) is None
    record("b", "2.5")
    for model, row in (("eur", {"unit": "audio_second", "price_per_audio_second": "0.1", "currency": "EUR"}),
                       ("chf", {"unit": "audio_second", "price_per_audio_second": "0.1", "currency": "CHF"}),
                       ("invalid", {"unit": "audio_second"}), ("missing", None), ("token", None)):
        if row is not None:
            settings.AI_MODEL_PRICES_USD_PER_MILLION[model] = row
        assert record(model, "0", model=model).cost_usd_micros is None
    token = record_ai_call(user=None, provider="test", model="token", input_tokens=2, purpose="chat")
    assert token.unit == "token" and token.audio_seconds is None and token.input_tokens == 2
    assert not AISettlement.objects.exists()
    token_value = "duration-report-test"
    settings.DCM_BILLING_REPORT_TOKEN_SHA256 = [hashlib.sha256(token_value.encode()).hexdigest()]
    request = RequestFactory().get("/billing/cost-report/", HTTP_AUTHORIZATION=f"Bearer {token_value}")
    data = json.loads(views.cost_report(request).content)
    assert Decimal(data["audio_seconds"]) == Decimal("3.75")
    assert data["input_tokens"] == 2 and data["output_tokens"] == data["cache_tokens"] == 0
    assert data["ai_cost_usd_micros"] == 3752 and data["tokens_debited"] == 0
    speech = next(row for row in data["by_model"] if row["model"] == "speech")
    assert speech["unit"] == "audio_second" and Decimal(speech["audio_seconds"]) == Decimal("3.75")
    request.user = owner
    with patch.object(operator, "_guard", return_value=None):
        overview = json.loads(operator.overview(request).content)["ai_cost"]
    assert Decimal(overview["audio_seconds"]) == Decimal("3.75")
    assert overview["calls"] == data["calls"] and overview["usd_micros"] == 3752
    speech = next(row for row in overview["by_model"] if row["model"] == "speech")
    assert speech["unit"] == "audio_second" and Decimal(speech["audio_seconds"]) == Decimal("3.75")


def test_duration_reports_separate_purposes_and_units(settings, owner):
    settings.DCM_BILLING_APP = "duration-purposes"
    settings.AI_MODEL_PRICES_USD_PER_MILLION["speech"]["currency"] = "USD"
    for purpose, seconds in (("transcription", "1"), ("translation", "2.5"), ("transcription", "3")):
        assert record_ai_call(user=owner, provider="test", model="speech", purpose=purpose,
                              audio_seconds=seconds) is not None
    assert record_ai_call(user=owner, provider="test", model="token", purpose="transcription",
                          input_tokens=2) is not None
    token_value = "duration-purpose-report-test"
    settings.DCM_BILLING_REPORT_TOKEN_SHA256 = [hashlib.sha256(token_value.encode()).hexdigest()]
    request = RequestFactory().get("/billing/cost-report/", HTTP_AUTHORIZATION=f"Bearer {token_value}")
    report = json.loads(views.cost_report(request).content)
    request.user = owner
    with patch.object(operator, "_guard", return_value=None):
        overview = json.loads(operator.overview(request).content)["ai_cost"]
    for data, cost_key in ((report, "cost_usd_micros"), (overview, "usd_micros")):
        rows = data["by_purpose"]
        assert [(r["purpose"], r["unit"]) for r in rows] == [
            ("transcription", "audio_second"), ("transcription", "token"), ("translation", "audio_second")]
        assert [r["calls"] for r in rows] == [2, 1, 1]
        assert all(isinstance(r["audio_seconds"], str) for r in rows)
        assert [Decimal(r["audio_seconds"]) for r in rows] == [Decimal("4"), Decimal("0"), Decimal("2.5")]
        assert rows[1]["audio_seconds"] == "0"
        assert [r[cost_key] for r in rows] == [4000, 2, 2500]


def test_reports_preserve_model_shapes_for_mixed_and_single_units(settings, owner):
    settings.DCM_BILLING_APP = "duration-mixed"
    for model, unit, seconds in (("mixed", "token", None),
                                 ("mixed", "audio_second", "1.25"),
                                 ("mixed", "audio_second", "2.5"),
                                 ("token-only", "token", None),
                                 ("duration-only", "audio_second", "0")):
        AICostRecord.objects.create(app=settings.DCM_BILLING_APP, provider="test", model=model,
            user=owner, unit=unit, audio_seconds=seconds, purpose="test", cost_usd_micros=1)
    token_value = "duration-mixed-report-test"
    settings.DCM_BILLING_REPORT_TOKEN_SHA256 = [hashlib.sha256(token_value.encode()).hexdigest()]
    request = RequestFactory().get("/billing/cost-report/", HTTP_AUTHORIZATION=f"Bearer {token_value}")
    report = json.loads(views.cost_report(request).content)
    request.user = owner
    with patch.object(operator, "_guard", return_value=None):
        overview = json.loads(operator.overview(request).content)["ai_cost"]
    for data, token_keys in ((report, {"provider", "model", "calls", "cost_usd_micros"}),
                             (overview, {"provider", "model", "calls", "usd_micros",
                                         "input_tokens", "output_tokens", "cache_tokens"})):
        rows = {row["model"]: row for row in data["by_model"]}
        mixed = rows["mixed"]
        assert mixed["calls"] == 3
        assert isinstance(mixed["audio_seconds"], str)
        assert Decimal(mixed["audio_seconds"]) == Decimal("3.75")
        assert "unit" not in mixed
        assert set(rows["token-only"]) == token_keys
        duration = rows["duration-only"]
        assert duration["unit"] == "audio_second"
        assert isinstance(duration["audio_seconds"], str)
        assert Decimal(duration["audio_seconds"]) == 0


@pytest.mark.parametrize("currency,extra,expected", [
    ("USD", 500, 1500), ("EUR", 500, 500), ("EUR", 0, None),
    ("CHF", 500, 500), ("CHF", 0, None), (None, 500, 500), (None, 0, None),
])
def test_duration_record_preserves_extra_cost(settings, owner, currency, extra, expected):
    if currency is None:
        settings.AI_MODEL_PRICES_USD_PER_MILLION = {}
    else:
        settings.AI_MODEL_PRICES_USD_PER_MILLION["speech"]["currency"] = currency
    row = record_ai_call(user=owner, provider="test", model="speech", purpose="transcription",
                         audio_seconds="1", extra_cost_usd_micros=extra)
    assert row is not None
    row.refresh_from_db()
    assert row.cost_usd_micros == expected
