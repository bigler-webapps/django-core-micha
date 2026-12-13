import pytest
from django.contrib.auth import get_user_model

from datetime import timedelta

from django_core_micha.billing.metering import MeteringError, reconcile_ai_reservations, reserve_ai_cost
from django_core_micha.billing.metering_settlement import reverse_ai_settlement, settle_ai_reservation
from django_core_micha.billing.models import AIReservation, TokenAccount, TokenEntry
from django_core_micha.billing.services import InsufficientTokens, debit_tokens, grant_tokens, reverse_debit, token_balance

pytestmark = pytest.mark.django_db


def test_legacy_debit_preserves_holds_and_settlement(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {'cost': {'input': '10000', 'output': '0', 'currency': 'CHF'}}
    user = get_user_model().objects.create_user(username='legacy-holds')
    grant_tokens(user, 3, reference='grant', purpose='test')
    old = debit_tokens(user, 1, purpose='test', reference='old')
    reserve_ai_cost(user, reference='hold', purpose='test', model='cost', max_input_tokens=1, max_output_tokens=1)
    before = list(TokenEntry.objects.values())
    with pytest.raises(InsufficientTokens, match='insufficient_tokens'):
        debit_tokens(user, 2, purpose='test', reference='too-much')
    assert list(TokenEntry.objects.values()) == before
    assert debit_tokens(user, 1, purpose='test', reference='old').pk == old.pk
    debit_tokens(user, 1, purpose='test', reference='within')
    settlement = settle_ai_reservation(user, 'hold', input_tokens=1, output_tokens=0)
    assert settlement.charged_pico == 10**10 and settlement.tokens_debited == 1
    assert token_balance(user) == 0


def test_legacy_debit_preserves_fractional_carry():
    user = get_user_model().objects.create_user(username='legacy-carry')
    grant_tokens(user, 1, reference='grant', purpose='test')
    TokenAccount.objects.filter(user=user).update(fractional_carry_pico=3 * 10**9)
    before = list(TokenEntry.objects.values())
    with pytest.raises(InsufficientTokens, match='insufficient_tokens'):
        debit_tokens(user, 1, purpose='test', reference='blocked')
    assert list(TokenEntry.objects.values()) == before


CHEAP = {'cost': {'input': '10000', 'output': '0', 'currency': 'CHF'}}


def _hold(user, reference='hold'):
    return reserve_ai_cost(user, reference=reference, purpose='test', model='cost', max_input_tokens=1, max_output_tokens=1)


def test_uncertain_hold_still_blocks_legacy_debit(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = CHEAP
    user = get_user_model().objects.create_user(username='uncertain-hold')
    grant_tokens(user, 2, reference='grant', purpose='test')
    hold = _hold(user)
    reconcile_ai_reservations(owner=user, now=hold.hold_expires_at + timedelta(seconds=1))
    assert AIReservation.objects.get(reference='hold').status == 'uncertain'
    with pytest.raises(InsufficientTokens, match='insufficient_tokens'):
        debit_tokens(user, 2, purpose='test', reference='blocked')


def test_ai_settlement_debit_has_one_restore_path(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = CHEAP
    user = get_user_model().objects.create_user(username='one-restore')
    grant_tokens(user, 3, reference='grant', purpose='test')
    _hold(user)
    settle_ai_reservation(user, 'hold', input_tokens=1, output_tokens=0)
    before = list(TokenEntry.objects.values())
    with pytest.raises(ValueError, match='use_reverse_ai_settlement'):
        reverse_debit(user, reference='ai:hold', reason='test')
    assert list(TokenEntry.objects.values()) == before
    reverse_ai_settlement(user, 'hold', reason='test')
    assert token_balance(user) == 3


def test_settlement_refuses_a_foreign_debit_reference(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = CHEAP
    user = get_user_model().objects.create_user(username='foreign-ref')
    grant_tokens(user, 3, reference='grant', purpose='test')
    debit_tokens(user, 1, purpose='test', reference='ai:hold')
    _hold(user)
    with pytest.raises(MeteringError, match='ai_debit_reference_conflict'):
        settle_ai_reservation(user, 'hold', input_tokens=1, output_tokens=0)
    assert AIReservation.objects.get(reference='hold').status == 'reserved'


def test_reservation_reference_length_is_bounded(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = CHEAP
    user = get_user_model().objects.create_user(username='long-ref')
    grant_tokens(user, 3, reference='grant', purpose='test')
    with pytest.raises(MeteringError, match='reference_too_long'):
        _hold(user, 'x' * 201)
    _hold(user, 'x' * 200)
    assert settle_ai_reservation(user, 'x' * 200, input_tokens=1, output_tokens=0).tokens_debited == 1
