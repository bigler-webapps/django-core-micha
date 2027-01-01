import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from django_core_micha.billing.metering import reserve_ai_cost, release_ai_reservation, reconcile_ai_reservations
from django_core_micha.billing.metering_audit import audit_ai_metering, repair_ai_carry
from django_core_micha.billing.metering_settlement import settle_ai_reservation, reverse_ai_settlement
from django_core_micha.billing.models import CentralPurchase, AIReservation, AISettlement, AISettlementReversal, FxRateSnapshot, TokenAccount, TokenEntry
from django_core_micha.billing.services import debit_tokens, grant_tokens, reverse_debit, record_ai_call


@pytest.mark.django_db(transaction=True)
def test_upgrade_preserves_legacy_rows():
    user = get_user_model().objects.create_user(username='migration-legacy')
    try:
        executor = MigrationExecutor(connection)
        executor.migrate([('dcm_billing', '0009_isolated_customer_flow')])
        apps = executor.loader.project_state([('dcm_billing', '0009_isolated_customer_flow')]).apps
        account = apps.get_model('dcm_billing', 'TokenAccount').objects.create(user_id=user.pk)
        entries = apps.get_model('dcm_billing', 'TokenEntry')
        entries.objects.create(account_id=account.pk, kind='grant', amount=5, remaining=4, reference='old-grant')
        entries.objects.create(account_id=account.pk, kind='debit', amount=-1, reference='old-debit')
        apps.get_model('dcm_billing', 'AICostRecord').objects.create(user_id=user.pk, provider='old', model='old', purpose='old')
        apps.get_model('dcm_billing', 'Purchase').objects.create(user_id=user.pk, kind='token_package', plan_key='old', stripe_object_id='old-purchase', amount_paid_cents=10, currency='chf', purchased_at=timezone.now())
        apps.get_model('dcm_billing', 'Contract').objects.create(user_id=user.pk, app='old', kind='token_package', plan_key='old', stripe_object_id='old-contract')
        MigrationExecutor(connection).migrate([('dcm_billing', '0010_ai_metering')])
        upgraded = MigrationExecutor(connection).loader.project_state([('dcm_billing', '0010_ai_metering')]).apps
        assert upgraded.get_model('dcm_billing', 'TokenAccount').objects.get(pk=account.pk).fractional_carry_pico == 0
        assert upgraded.get_model('dcm_billing', 'TokenEntry').objects.get(reference='old-grant').remaining == 4
        assert upgraded.get_model('dcm_billing', 'TokenEntry').objects.get(reference='old-debit').amount == -1
        assert apps.get_model('dcm_billing', 'AICostRecord').objects.filter(user_id=user.pk, provider='old').exists()
        assert apps.get_model('dcm_billing', 'Purchase').objects.filter(stripe_object_id='old-purchase').exists()
        assert apps.get_model('dcm_billing', 'Contract').objects.filter(stripe_object_id='old-contract').exists()
    finally:
        call_command('migrate', run_syncdb=True, verbosity=0)


@pytest.mark.django_db(transaction=True)
def test_team_pool_upgrade_keeps_user_accounts_and_requires_one_owner():
    user = get_user_model().objects.create_user(username='before-team-pool')
    before = [('dcm_billing', '0027_purchase_state')]
    after = [('dcm_billing', '0028_billing_team')]
    try:
        executor = MigrationExecutor(connection)
        executor.migrate(before)
        apps = executor.loader.project_state(before).apps
        account = apps.get_model('dcm_billing', 'TokenAccount').objects.create(user_id=user.pk, fractional_carry_pico=41)
        MigrationExecutor(connection).migrate(after)
        upgraded = MigrationExecutor(connection).loader.project_state(after).apps
        accounts = upgraded.get_model('dcm_billing', 'TokenAccount').objects
        kept = accounts.get(pk=account.pk)
        assert (kept.user_id, kept.team_package_id, kept.team_id, kept.fractional_carry_pico) == (user.pk, None, None, 41)
        purchase = upgraded.get_model('dcm_billing', 'CentralPurchase').objects.create(
            user_id=user.pk, app='sample', purchase_id='team-1', product_id='team', kind='team_monthly', status='active')
        team = upgraded.get_model('dcm_billing', 'BillingTeam').objects.create(payer_id=user.pk, purchase_id=purchase.pk)
        assert accounts.create(team_id=team.pk).user_id is None
        for owners in ({}, {'user_id': user.pk, 'team_id': team.pk}):
            with pytest.raises(IntegrityError), transaction.atomic():
                accounts.create(**owners)
    finally:
        call_command('migrate', run_syncdb=True, verbosity=0)


@pytest.mark.django_db
def test_prewrite_abort_keeps_additive_schema_and_legacy_behavior():
    user = get_user_model().objects.create_user(username='prewrite-abort')
    grant_tokens(user, 2, reference='grant', purpose='test')
    debit = debit_tokens(user, 1, reference='new-debit', purpose='test')
    assert debit.amount == -1
    assert reverse_debit(user, reference='new-debit', reason='test').amount == 1
    assert record_ai_call(user=user, provider='test', model='test', purpose='test')
    assert not any(model.objects.exists() for model in (AIReservation, AISettlement, AISettlementReversal, FxRateSnapshot))


@pytest.mark.django_db
def test_forward_correction_preserves_financial_rows(settings):
    from datetime import timedelta
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {'cheap': {'input': '4000', 'output': '0', 'currency': 'CHF'}}
    user = get_user_model().objects.create_user(username='migration-forward')
    grant_tokens(user, 4, reference='grant', purpose='test')
    def reserve(ref): return reserve_ai_cost(user, reference=ref, purpose='test', model='cheap', max_input_tokens=1, max_output_tokens=1)
    reserve('settled'); settled = settle_ai_reservation(user, 'settled', input_tokens=1, output_tokens=0)
    reserve('reversed'); settle_ai_reservation(user, 'reversed', input_tokens=1, output_tokens=0); reverse_ai_settlement(user, 'reversed', reason='test')
    hold = reserve('uncertain'); reconcile_ai_reservations(owner=user, now=hold.hold_expires_at + timedelta(seconds=1))
    reserve('reserved'); reserve('released'); release_ai_reservation(user, 'released', reason='test')
    assert audit_ai_metering(user)['ok']
    account = TokenAccount.objects.get(user=user)
    before = tuple(list(model.objects.values()) for model in (AIReservation, AISettlement, AISettlementReversal))
    original = account.fractional_carry_pico
    TokenAccount.objects.filter(pk=account.pk).update(fractional_carry_pico=original + 1)
    assert 'ledger_mismatch' in audit_ai_metering(user)['problems']
    assert repair_ai_carry(user)['changed']
    assert not repair_ai_carry(user)['changed']
    account.refresh_from_db()
    assert account.fractional_carry_pico == original
    assert before == tuple(list(model.objects.values()) for model in (AIReservation, AISettlement, AISettlementReversal))
    assert audit_ai_metering(user)['ok']


@pytest.mark.django_db
@pytest.mark.parametrize('funded', [False, True])
def test_forward_repair_whole_tokens_is_atomic(settings, funded):
    from django_core_micha.billing.services import InsufficientTokens
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {'cheap': {'input': '4000', 'output': '0', 'currency': 'CHF'}}
    user = get_user_model().objects.create_user(username='repair')
    grant_tokens(user, 3 if funded else 1, reference='grant', purpose='test')
    reserve_ai_cost(user, reference='settled', purpose='test', model='cheap', max_input_tokens=1, max_output_tokens=1)
    settled = settle_ai_reservation(user, 'settled', input_tokens=1, output_tokens=0)
    AISettlement.objects.filter(pk=settled.pk).update(charged_pico=settled.charged_pico + 2 * 10**10)
    account = TokenAccount.objects.get(user=user)
    before = (account.fractional_carry_pico, list(TokenEntry.objects.values()), list(AISettlement.objects.values()), list(AIReservation.objects.values()), list(AISettlementReversal.objects.values()))
    if not funded:
        with pytest.raises(InsufficientTokens):
            repair_ai_carry(user)
        account.refresh_from_db()
        assert before == (account.fractional_carry_pico, list(TokenEntry.objects.values()), list(AISettlement.objects.values()), list(AIReservation.objects.values()), list(AISettlementReversal.objects.values()))
    else:
        assert repair_ai_carry(user)['tokens_corrected'] == 2
        assert TokenEntry.objects.get(reference='ai-repair:1').amount == -2
        assert audit_ai_metering(user)['ok']



@pytest.mark.django_db
def test_metering_migration_matches_models():
    call_command('makemigrations', 'dcm_billing', 'dcm_ai_policy', check=True, dry_run=True, verbosity=0)


@pytest.mark.django_db
def test_shop_migration_matches_models():
    call_command('makemigrations', 'dcm_shop', check=True, dry_run=True, verbosity=0)


@pytest.mark.django_db(transaction=True)
def test_upgrade_keeps_a_stored_purchase_without_a_failed_renewal():
    user = get_user_model().objects.create_user(username="prior-purchase")
    target = [("dcm_billing", "0033_purchase_resume_requested_at")]
    try:
        executor = MigrationExecutor(connection)
        executor.migrate(target)
        apps = executor.loader.project_state(target).apps
        apps.get_model("dcm_billing", "CentralPurchase").objects.create(
            user_id=user.pk, app="sample", purchase_id="old", product_id="personal", kind="personal_monthly",
            status="active", period_end=timezone.now())
    finally:
        call_command("migrate", run_syncdb=True, verbosity=0)
    row = CentralPurchase.objects.get(purchase_id="old")
    assert (row.status, row.renewal_failed_at) == ("active", None)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("baseline", ["0010_ai_metering", "0019_metering_allowance"])
def test_upgrade_keeps_prior_holds_of_user_accounts(baseline):
    user = get_user_model().objects.create_user(username="prior-metering")
    target = [("dcm_billing", baseline)]
    try:
        executor = MigrationExecutor(connection)
        executor.migrate(target)
        apps = executor.loader.project_state(target).apps
        account = apps.get_model("dcm_billing", "TokenAccount").objects.create(
            user_id=user.pk, fractional_carry_pico=41)
        apps.get_model("dcm_billing", "AIReservation").objects.create(
            account_id=account.pk, reference="previous", status="reserved", reserved_pico=77,
            pinned_rates={}, hold_expires_at=timezone.now())
    finally:
        call_command("migrate", run_syncdb=True, verbosity=0)
    hold = AIReservation.objects.get(reference="previous")
    assert hold.account.fractional_carry_pico == 41 and hold.reserved_pico == 77
