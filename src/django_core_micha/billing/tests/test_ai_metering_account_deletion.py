from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from django_core_micha.billing.tests.fx_support import seed_fx_snapshot
from django_core_micha.billing.metering import reserve_ai_cost
from django_core_micha.billing.metering_settlement import settle_ai_reservation, reverse_ai_settlement
from django_core_micha.billing.models import AIReservation, AISettlement, AISettlementReversal, FxRateSnapshot, TeamPackage
from django_core_micha.billing.services import grant_tokens


@pytest.mark.django_db
@pytest.mark.parametrize('team', [False, True])
def test_deleting_owner_cascades_metering_but_keeps_fx(settings, team):
    now = timezone.now()
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {'cost': {'input': '10000', 'output': '0', 'currency': 'USD'}}
    user = get_user_model().objects.create_user(username='deletion')
    owner = user
    if team:
        owner = TeamPackage.objects.create(owner=user, plan_key='team', seats=1, starts_at=now,
                                           ends_at=now + timedelta(days=1), stripe_ref='delete-team')
    snapshot, _ = seed_fx_snapshot({'provider': 'test', 'base': 'USD', 'quote_date': now.date().isoformat(),
        'published_at': now.isoformat(), 'effective_at': now.isoformat(), 'rates': {'CHF': '1'}, 'revision': 1}, now=now)
    grant_tokens(owner, 1, reference='grant', purpose='test')
    reserve_ai_cost(owner, reference='hold', purpose='test', model='cost', max_input_tokens=1, max_output_tokens=1)
    settlement = settle_ai_reservation(owner, 'hold', input_tokens=1, output_tokens=0)
    assert settlement.debit_entry_id
    reverse_ai_settlement(owner, 'hold', reason='test')
    if team:
        owner.delete()
    else:
        user.delete()
    assert not AIReservation.objects.exists()
    assert not AISettlement.objects.exists()
    assert not AISettlementReversal.objects.exists()
    assert FxRateSnapshot.objects.filter(pk=snapshot.pk).exists()
