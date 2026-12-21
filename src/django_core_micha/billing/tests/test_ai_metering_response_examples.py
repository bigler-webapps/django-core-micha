from datetime import datetime, timezone, timedelta

import pytest
from django.contrib.auth import get_user_model
from django_core_micha.billing.fx import FxError
from django_core_micha.billing.tests.fx_support import seed_fx_snapshot
from django_core_micha.billing.metering import MeteringError, ai_balance, release_ai_reservation, reserve_ai_cost
from django_core_micha.billing.metering_prices import UnpricedRoute
from django_core_micha.billing.metering_settlement import reverse_ai_settlement, settle_ai_reservation
from django_core_micha.billing.services import InsufficientTokens, grant_tokens

pytestmark = pytest.mark.django_db


def test_balance_examples_and_rejections(settings):
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {
        'cheap': {'input': '4000', 'output': '0', 'currency': 'CHF'},
        'nine': {'input': '9000', 'output': '0', 'currency': 'CHF'},
        'usd': {'input': '1', 'output': '0', 'currency': 'USD'}}
    user = get_user_model().objects.create_user(username='response-example')
    grant_tokens(user, 2, reference='initial', purpose='test')
    payload = {'provider': 'example', 'base': 'USD', 'quote_date': now.date().isoformat(),
               'published_at': now.isoformat(), 'effective_at': now.isoformat(), 'revision': 1,
               'rates': {'CHF': '0.90', 'EUR': '0.75'}}
    def reserve(ref, model='cheap', **kwargs):
        return reserve_ai_cost(user, reference=ref, purpose='test', model=model,
                               max_input_tokens=1, max_output_tokens=kwargs.get('max_output_tokens', 1), now=kwargs.get('now', now))
    with pytest.raises(FxError, match='^fx_quote_missing$'):
        reserve('missing', 'usd')
    seed_fx_snapshot(payload, now=now)
    assert ai_balance(user, now=now) == {'currency': 'CHF', 'token_value_chf': '0.01', 'tokens': 2, 'fractional_carry_chf': '0', 'open_holds_chf': '0', 'spendable_chf': '0.02', 'settled_chf': '0', 'overrun_chf': '0', 'settlements': 0}
    reserve('one')
    assert ai_balance(user, now=now) == {'currency': 'CHF', 'token_value_chf': '0.01', 'tokens': 2, 'fractional_carry_chf': '0', 'open_holds_chf': '0.004', 'spendable_chf': '0.016', 'settled_chf': '0', 'overrun_chf': '0', 'settlements': 0}
    settle_ai_reservation(user, 'one', input_tokens=1, output_tokens=0, now=now)
    assert ai_balance(user, now=now) == {'currency': 'CHF', 'token_value_chf': '0.01', 'tokens': 2, 'fractional_carry_chf': '0.004', 'open_holds_chf': '0', 'spendable_chf': '0.016', 'settled_chf': '0.004', 'overrun_chf': '0', 'settlements': 1}
    reserve('two', 'nine'); settle_ai_reservation(user, 'two', input_tokens=1, output_tokens=0, now=now)
    assert ai_balance(user, now=now) == {'currency': 'CHF', 'token_value_chf': '0.01', 'tokens': 1, 'fractional_carry_chf': '0.003', 'open_holds_chf': '0', 'spendable_chf': '0.007', 'settled_chf': '0.013', 'overrun_chf': '0', 'settlements': 2}
    reverse_ai_settlement(user, 'one', reason='error', now=now)
    assert ai_balance(user, now=now) == {'currency': 'CHF', 'token_value_chf': '0.01', 'tokens': 2, 'fractional_carry_chf': '0.009', 'open_holds_chf': '0', 'spendable_chf': '0.011', 'settled_chf': '0.009', 'overrun_chf': '0', 'settlements': 2}
    for error, code, action in [
        (InsufficientTokens, 'insufficient_tokens', lambda: reserve('large', 'nine', now=now) if False else reserve_ai_cost(user, reference='large', purpose='test', model='nine', max_input_tokens=2, max_output_tokens=1, now=now)),
        (UnpricedRoute, 'unpriced_route', lambda: reserve('unknown', 'unknown')),
        (UnpricedRoute, 'unbounded_cost', lambda: reserve('unbounded', max_output_tokens=None)),
        (FxError, 'fx_quote_stale', lambda: reserve('stale', 'usd', now=now + timedelta(hours=73))),
        (MeteringError, 'ai_reservation_reference_reused', lambda: reserve('two', 'cheap')),
        (MeteringError, 'ai_usage_conflict', lambda: settle_ai_reservation(user, 'two', input_tokens=0, output_tokens=0)),
        (MeteringError, 'unknown_reservation', lambda: release_ai_reservation(user, 'absent', reason='test')),
    ]:
        with pytest.raises(error, match=f'^{code}$'): action()
    reserve('release'); release_ai_reservation(user, 'release', reason='failed')
    with pytest.raises(MeteringError, match='^reservation_released$'):
        settle_ai_reservation(user, 'release', input_tokens=1, output_tokens=0)
