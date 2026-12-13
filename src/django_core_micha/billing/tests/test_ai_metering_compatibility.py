import inspect
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from django_core_micha.ai_policy.masking import apply_masking, get_masking_profile
from django_core_micha.billing import fx, metering, metering_audit, metering_prices, metering_settlement
from django_core_micha.billing.fx import accept_fx_snapshot
from django_core_micha.billing.metering import reconcile_ai_reservations, release_ai_reservation, reserve_ai_cost
from django_core_micha.billing.metering_settlement import reverse_ai_settlement, settle_ai_reservation
from django_core_micha.billing.models import AICostRecord, AIReservation, AISettlement, FxRateSnapshot, Purchase, TokenAccount, TokenEntry
from django_core_micha.billing.services import InsufficientTokens, grant_tokens, record_ai_call, settle_ai_usage

pytestmark = pytest.mark.django_db


def test_legacy_hook_without_managed_modes(settings):
    settings.DCM_BILLING_APP = 'example'
    calls = []
    settings.DCM_AI_USAGE_SETTLEMENT_HOOK = lambda user, usage: calls.append((user.pk, usage.pk))
    user = get_user_model().objects.create_user(username='legacy-hook')
    row = record_ai_call(user=user, provider='example', model='example', input_tokens=1, purpose='workload', source_id='example')
    assert settle_ai_usage(row.pk) and settle_ai_usage(row.pk)
    assert calls == [(user.pk, row.pk)]
    assert not AIReservation.objects.exists() and not AISettlement.objects.exists() and not FxRateSnapshot.objects.exists()


def test_metering_does_not_change_masking_or_purchase(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {'cheap': {'input': '4000', 'output': '0', 'currency': 'CHF'}}
    user = get_user_model().objects.create_user(username='masking-compatibility')
    grant_tokens(user, 1, reference='grant', purpose='test')
    settings.DCM_AI_POLICY_ENABLED = True
    settings.DCM_AI_POLICY_APP_ID = 'example'
    settings.DCM_AI_POLICY_ENVIRONMENT = 'test'
    def profile(name, kinds, includes, detectors):
        return {'id': name, 'version': 1, 'includes': includes, 'detectors': detectors,
                'types': {kind: {'action': 'mask', 'restorable': False} for kind in kinds},
                'name_restoration': 'none'}
    apply_masking({'schema': 1, 'revision': 1, 'environment': 'test', 'profiles': {
        'baseline': profile('baseline', ('birth_date', 'iban', 'bank_account_number', 'card_number'), [], ['deterministic']),
        'context': profile('context', ('person_name', 'address', 'phone', 'email'), ['baseline'], ['deterministic', 'local_context'])}})
    before = get_masking_profile('baseline')
    assert before is not None
    def check(): assert get_masking_profile('baseline') == before
    now = timezone.now()
    payload = {'provider': 'example', 'base': 'USD', 'quote_date': now.date().isoformat(), 'published_at': now.isoformat(), 'effective_at': now.isoformat(), 'revision': 1, 'rates': {'CHF': '0.9'}}
    accept_fx_snapshot(payload, now=now); check()
    def reserve(ref): return reserve_ai_cost(user, reference=ref, purpose='test', model='cheap', max_input_tokens=1, max_output_tokens=1)
    with patch('django_core_micha.billing.stripe_service._stripe', side_effect=AssertionError('Stripe called')):
        reserve('one'); check()
        settlement = settle_ai_reservation(user, 'one', input_tokens=1, output_tokens=0); check()
        reserve('release'); release_ai_reservation(user, 'release', reason='failure'); check()
        reverse_ai_settlement(user, 'one', reason='failure'); check()
        hold = reserve('uncertain'); reconcile_ai_reservations(owner=user, now=hold.hold_expires_at + timedelta(seconds=1)); check()
        with pytest.raises(InsufficientTokens): reserve_ai_cost(user, reference='exhausted', purpose='test', model='cheap', max_input_tokens=2, max_output_tokens=1)
    assert not Purchase.objects.exists() and not TokenEntry.objects.filter(kind='purchase').exists()
    assert not TokenEntry.objects.filter(kind='adjustment').exclude(reference__startswith='ai-reversal:').exists()
    for module in (fx, metering, metering_audit, metering_prices, metering_settlement):
        assert 'django_core_micha.privacy' not in inspect.getsource(module)
    with pytest.raises(ValueError, match='immutable_record'): settlement.save()
    with pytest.raises(ValueError, match='immutable_record'): settlement.delete()
    carry = TokenAccount.objects.get(user=user).fractional_carry_pico
    payload['revision'] = 2; payload['rates'] = {'CHF': '0.8'}
    accept_fx_snapshot(payload, now=now)
    settings.AI_MODEL_PRICES_USD_PER_MILLION['cheap']['input'] = '9999'
    assert settle_ai_reservation(user, 'one', input_tokens=1, output_tokens=0).pk == settlement.pk
    assert TokenAccount.objects.get(user=user).fractional_carry_pico == carry



