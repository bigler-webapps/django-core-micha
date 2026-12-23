from datetime import datetime, time, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from django_core_micha.billing.tests.fx_support import seed_fx_snapshot
from django_core_micha.billing.metering import reserve_ai_cost
from django_core_micha.billing.metering_settlement import settle_ai_reservation, reverse_ai_settlement
from django_core_micha.billing.models import (AIReservation, AISettlement, AISettlementReversal, BillingTeam,
    AICostRecord, CentralPurchase, FxRateSnapshot, TokenEntry)
from django_core_micha.billing.services import grant_tokens
from django_core_micha.ai_policy.ai_guard import settle
from django_core_micha.ai_policy.models import AIGuardReservation


@pytest.mark.django_db
def test_member_guard_history_is_anonymous_and_late_settlement_cannot_charge():
    payer = get_user_model().objects.create_user(username="payer")
    member = get_user_model().objects.create_user(username="member")
    now = timezone.now()
    month = timezone.localdate(now).replace(day=1)
    month_start = timezone.make_aware(datetime.combine(month, time.min))
    purchase = CentralPurchase.objects.create(user=payer, app="sample", purchase_id="team",
        product_id="team", kind="team_monthly", status="active", period_start=now,
        period_end=now + timedelta(days=1))
    team = BillingTeam.objects.create(payer=payer, purchase=purchase)
    calls = AIGuardReservation.objects
    for ref in ("turn-one", "turn-two", "tokens", "free", "open"):
        mode = ref if ref in ("tokens", "free") else "pool"
        calls.create(user=member, reference=ref, request_fingerprint="personal", purpose="project",
                     month=month, mode=mode, pool_team_id=team.pk if mode == "pool" else None,
                     status="reserved" if ref == "open" else "settled", resolved_at=None if ref == "open" else now)
    calls.filter(user=member, status="settled").update(
        created_at=month_start + timedelta(hours=1), release_reason="personal"
    )
    member.delete()
    rows = list(calls.all())
    assert len(rows) == len({row.reference for row in rows}) == 2
    for row in rows:
        assert row.user_id is None and row.pool_team_id == team.pk
        assert row.status == "settled" and row.mode == "pool"
        assert not row.request_fingerprint and not row.purpose and not row.release_reason
        assert "turn" not in row.reference
        assert row.created_at == month_start
        assert row.resolved_at is None
    replay = settle(rows[0].reference, input_tokens=1)
    assert replay == rows[0]
    assert replay.tokens_debited == 0
    assert not TokenEntry.objects.exists()
    assert not AICostRecord.objects.exists()
    with pytest.raises(ValueError, match="unknown_reservation"):
        settle("open", input_tokens=1)
    payer.delete()
    assert not calls.exists()


@pytest.mark.django_db
def test_surviving_member_can_settle_open_pool_call_after_payer_deletion():
    payer = get_user_model().objects.create_user(username="payer")
    member = get_user_model().objects.create_user(username="member")
    now = timezone.now()
    purchase = CentralPurchase.objects.create(user=payer, app="sample", purchase_id="team",
        product_id="team", kind="team_monthly", status="active", period_start=now,
        period_end=now + timedelta(days=1))
    team = BillingTeam.objects.create(payer=payer, purchase=purchase)
    AIGuardReservation.objects.create(
        user=member, reference="member-open", month=timezone.localdate(now).replace(day=1),
        mode="pool", pool_team_id=team.pk, model="cost", reserved_tokens=1,
        price={"usd_per_million_input": "10000", "usd_per_million_output": "0",
               "tokens_per_million_input": "1000000", "tokens_per_million_output": "0"},
    )

    payer.delete()

    row = settle("member-open", input_tokens=1)
    assert row.user_id == member.pk
    assert row.status == "settled"
    assert row.tokens_due == 1
    assert row.tokens_debited == 0


@pytest.mark.django_db(transaction=True)
def test_nullable_guard_user_migration_preserves_existing_calls():
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    before = [("dcm_ai_policy", "0011_remove_team_route")]
    executor = MigrationExecutor(connection)
    try:
        executor.migrate(before)
        old = executor.loader.project_state(before).apps.get_model("dcm_ai_policy", "AIGuardReservation")
        user = get_user_model().objects.create_user(username="existing")
        row = old.objects.create(user_id=user.pk, reference="existing", month=timezone.now().date())
        MigrationExecutor(connection).migrate([("dcm_ai_policy", "0012_nullable_guard_user")])
        assert AIGuardReservation.objects.get(pk=row.pk).user_id == user.pk
        assert AIGuardReservation.objects.filter(pk=row.pk).update(user_id=None) == 1
        assert AIGuardReservation.objects.get(pk=row.pk).user_id is None
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())


@pytest.mark.django_db
@pytest.mark.parametrize('team', [False, True])
def test_deleting_owner_cascades_metering_but_keeps_fx(settings, team):
    now = timezone.now()
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {'cost': {'input': '10000', 'output': '0', 'currency': 'USD'}}
    user = get_user_model().objects.create_user(username='deletion')
    owner = user
    if team:
        purchase = CentralPurchase.objects.create(user=user, app='sample', purchase_id='delete-team',
            product_id='team', kind='team_monthly', status='active', period_start=now,
            period_end=now + timedelta(days=1))
        owner = BillingTeam.objects.create(payer=user, purchase=purchase)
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
