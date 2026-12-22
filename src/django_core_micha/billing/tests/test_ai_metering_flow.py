from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from django_core_micha.billing.metering import (MeteringError, TOKEN_PICO, ai_balance,
    reconcile_ai_reservations, release_ai_reservation, reserve_ai_cost)
from django_core_micha.billing.metering_settlement import reverse_ai_settlement, settle_ai_reservation
from django_core_micha.billing.metering_prices import UnpricedRoute
from django_core_micha.billing.models import (AIReservation, AISettlement, BillingTeam, CentralPurchase,
    TokenAccount, TokenEntry)
from django_core_micha.billing.services import InsufficientTokens, grant_tokens, record_ai_call

pytestmark = pytest.mark.django_db


@pytest.fixture
def setup(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {
        str(n): {"input": str(n * 1000), "output": "0", "currency": "CHF"} for n in (3, 4, 6, 7, 8, 9)
    }
    user = get_user_model().objects.create_user(username="metering")
    grant_tokens(user, 2, reference="initial", purpose="test")
    return user


def reserve(user, ref, rate, now=None):
    return reserve_ai_cost(user, reference=ref, purpose="chat", model=str(rate), max_input_tokens=1, max_output_tokens=1, now=now)


def settle(user, ref, now=None):
    return settle_ai_reservation(user, ref, input_tokens=1, output_tokens=0, now=now)


def test_carry_exact_settlement_and_isolation(setup):
    u = setup
    other = get_user_model().objects.create_user(username="other")
    now = timezone.now()
    purchase = CentralPurchase.objects.create(user=u, app="sample", purchase_id="team-meter", product_id="team",
        kind="team_monthly", status="active", period_start=now, period_end=now + timedelta(days=3))
    team = BillingTeam.objects.create(payer=u, purchase=purchase)
    grant_tokens(other, 1, reference="other", purpose="test")
    grant_tokens(team, 1, reference="team", purpose="test")
    reserve(u, "a", 4, now); settle(u, "a", now)
    reserve(u, "b", 6, now + timedelta(days=1)); settle(u, "b", now + timedelta(days=1))
    assert ai_balance(u)["fractional_carry_chf"] == "0"
    grant_tokens(u, 1, reference="next", purpose="test")
    reserve(u, "c", 4); settle(u, "c")
    reserve(u, "d", 9); settle(u, "d")
    assert ai_balance(u)["fractional_carry_chf"] == "0.003"
    reserve(u, "e", 7); settle(u, "e")
    assert ai_balance(u)["fractional_carry_chf"] == "0"
    assert ai_balance(other)["spendable_chf"] == ai_balance(team)["spendable_chf"] == "0.01"
    rows = AISettlement.objects.filter(reservation__account__user=u)
    assert sum(x.charged_pico for x in rows) == sum(x.tokens_debited for x in rows) * TOKEN_PICO


def test_capacity_retry_release_and_reconcile(setup):
    u = setup
    reserve(u, "a", 4); settle(u, "a")
    reserve(u, "b", 9); settle(u, "b")
    assert ai_balance(u)["spendable_chf"] == "0.007"
    with pytest.raises(InsufficientTokens): reserve(u, "too-large", 8)
    hold = reserve(u, "c", 7)
    assert reserve(u, "c", 7).pk == hold.pk
    with pytest.raises(MeteringError, match="ai_reservation_reference_reused"): reserve(u, "c", 6)
    with pytest.raises(InsufficientTokens): reserve(u, "blocked", 3)
    assert reconcile_ai_reservations(now=hold.hold_expires_at + timedelta(seconds=1)) == [(hold.account_id, "c")]
    assert reconcile_ai_reservations(now=hold.hold_expires_at + timedelta(seconds=2)) == []
    assert ai_balance(u)["spendable_chf"] == "0"
    release_ai_reservation(u, "c", reason="failed")
    release_ai_reservation(u, "c", reason="again")
    assert ai_balance(u)["spendable_chf"] == "0.007"
    with pytest.raises(MeteringError, match="reservation_released"): settle(u, "c")
    assert not TokenEntry.objects.filter(kind="purchase").exists()
    reserve(u, "d", 7); settled = settle(u, "d")
    assert settle(u, "d").pk == settled.pk
    with pytest.raises(MeteringError, match="ai_usage_conflict"):
        settle_ai_reservation(u, "d", input_tokens=0, output_tokens=0)
    with pytest.raises(MeteringError, match="reservation_settled"): release_ai_reservation(u, "d", reason="late")
    with pytest.raises(ValueError, match="immutable_record"): settled.save()


def test_uncertain_hold_can_settle(setup):
    u = setup
    hold = reserve(u, "uncertain", 4)
    reconcile_ai_reservations(now=hold.hold_expires_at + timedelta(seconds=1))
    result = settle(u, "uncertain", hold.hold_expires_at + timedelta(seconds=1))
    assert result.charged_pico == 4000000000
    assert ai_balance(u)["open_holds_chf"] == "0"


def test_reversal_reconciles_and_is_idempotent(setup):
    u = setup
    reserve(u, "a", 9); a = settle(u, "a")
    reserve(u, "b", 7); b = settle(u, "b")
    rev = reverse_ai_settlement(u, "a", reason="error")
    assert rev.tokens_restored == 1
    assert reverse_ai_settlement(u, "a", reason="again").pk == rev.pk
    account = TokenAccount.objects.get(user=u)
    assert b.charged_pico == (a.tokens_debited + b.tokens_debited - rev.tokens_restored) * TOKEN_PICO + account.fractional_carry_pico
    reverse_ai_settlement(u, "b", reason="error")
    assert ai_balance(u)["settled_chf"] == "0"


def test_expiry_unpriced_and_usage_exemptions(setup):
    u = setup
    now = timezone.now()
    grant = grant_tokens(u, 1, expires_at=now + timedelta(minutes=30), reference="expiring", purpose="test")
    TokenEntry.objects.filter(account=grant.account, reference="initial").update(remaining=0)
    with pytest.raises(InsufficientTokens): reserve(u, "expiry", 4, now)
    grant.expires_at = now + timedelta(hours=2); grant.save(update_fields=("expires_at",))
    hold = reserve(u, "expiry", 9, now)
    result = settle(u, "expiry", now + timedelta(hours=3))
    assert result.charged_pico == 0 and result.overrun_pico == hold.reserved_pico
    before = (TokenAccount.objects.count(), AIReservation.objects.count(), AISettlement.objects.count(), ai_balance(u))
    with pytest.raises(UnpricedRoute): reserve(u, "unknown", "missing")
    with pytest.raises(UnpricedRoute):
        reserve_ai_cost(u, reference="unbounded", purpose="chat", model="4", max_input_tokens=1, max_output_tokens=None)
    with patch("django_core_micha.ai_policy.resolver.source_config", return_value={"billing_source": "subscription"}):
        assert record_ai_call(user=u, provider="test", model="4", input_tokens=1, purpose="chat", source_id="sub")
        assert record_ai_call(user=None, provider="test", model="4", input_tokens=1, purpose="internal")
    assert before == (TokenAccount.objects.count(), AIReservation.objects.count(), AISettlement.objects.count(), ai_balance(u))
