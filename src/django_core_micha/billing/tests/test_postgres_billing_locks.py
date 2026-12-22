from concurrent.futures import ThreadPoolExecutor

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection

from django_core_micha.billing.services import grant_tokens

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner():
    return get_user_model().objects.create_user(username="billing-lock-owner", email="owner@example.test")


def _require_postgresql():
    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL row-lock semantics required")


@pytest.mark.django_db(transaction=True)
def test_parallel_ai_holds_and_settlement(owner, settings):
    _require_postgresql()
    from django_core_micha.billing.metering import reserve_ai_cost, ai_balance
    from django_core_micha.billing.metering_settlement import settle_ai_reservation
    from django_core_micha.billing.services import InsufficientTokens
    from django_core_micha.billing.models import AISettlement, TokenEntry
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {'cheap': {'input': '8000', 'output': '0', 'currency': 'CHF'}, 'small': {'input': '2000', 'output': '0', 'currency': 'CHF'}}
    grant_tokens(owner, 1, reference='parallel', purpose='test')
    reserve_ai_cost(owner, reference='prior', purpose='test', model='small', max_input_tokens=1, max_output_tokens=1)
    settle_ai_reservation(owner, 'prior', input_tokens=1, output_tokens=0)
    def run(fn):
        close_old_connections()
        try:
            return fn()
        except InsufficientTokens:
            return None
        finally:
            close_old_connections()
    def reserve(ref):
        return reserve_ai_cost(owner, reference=ref, purpose='test', model='cheap', max_input_tokens=1, max_output_tokens=1)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda n: run(lambda: reserve(f'claim-{n}')), range(6)))
    winners = [x for x in results if x is not None]
    assert len(winners) == 1
    assert ai_balance(owner)['open_holds_chf'] == '0.008'
    ref = winners[0].reference
    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(lambda _: run(lambda: reserve(ref)).pk, range(6)))
    assert set(ids) == {winners[0].pk}
    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(lambda _: run(lambda: settle_ai_reservation(owner, ref, input_tokens=1, output_tokens=0)).pk, range(6)))
    assert len(set(ids)) == 1 and AISettlement.objects.count() == 2
    assert TokenEntry.objects.filter(kind='debit').count() == 1
