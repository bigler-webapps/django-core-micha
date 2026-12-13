from types import SimpleNamespace

import pytest
import yaml
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from django_core_micha.billing import stripe_service
from django_core_micha.billing.contracts import contract_summary
from django_core_micha.billing.models import Contract, PublishedPriceIdentity, Purchase
from django_core_micha.billing.offer_catalogue import accept_validated_catalogue_snapshot
from django_core_micha.billing.tests.test_published_fulfilment import sales, binding


@pytest.mark.django_db
@pytest.mark.parametrize('currency,amount', [('chf', 1000), ('eur', 900)])
def test_contract_retains_agreed_price_after_catalogue_changes(sales, monkeypatch, currency, amount):
    from datetime import datetime, timezone as utc
    from django_core_micha.billing.models import CheckoutAttempt
    from django_core_micha.billing.payment_delivery import apply_delivery
    user, _, offers = sales
    metadata = binding(user, 'personal', currency)
    identity = PublishedPriceIdentity.objects.get(pk=metadata['price_identity'])
    CheckoutAttempt.objects.create(reference='agreed', user=user, app='sample', plan_key='personal',
        context='personal', idempotency_key='agreed', stripe_price_id=identity.price_ref)
    start = datetime(2024, 1, 1, tzinfo=utc.utc)
    end = datetime(2024, 2, 1, tzinfo=utc.utc)
    payload = {'version': 1, 'delivery_id': 'agreed', 'app': 'sample', 'environment': 'test',
        'purchase_ref': 'agreed', 'contract_ref': 'sub_agreed', 'sequence': 1, 'kind': 'payment_confirmed',
        'payer_ref': str(user.pk), 'beneficiary': {'type': 'personal', 'id': str(user.pk)},
        'price': {'offer_key': 'personal', 'term': 'month', 'currency': currency, 'offer_revision': 1,
                  'price_ref': identity.price_ref, 'amount_minor': amount},
        'term_start': start.isoformat(), 'term_end': end.isoformat(), 'payment_ref': 'payment-agreed',
        'amount_paid_minor': amount, 'currency': currency, 'occurred_at': start.isoformat()}
    assert apply_delivery(payload) == 'applied'
    contract = Contract.objects.get(stripe_object_id='sub_agreed')
    assert contract.published_price_id == identity.pk
    assert contract.purchase.amount_paid_cents == amount
    offers[0].update(name='Changed', available=False, token_allowance=99,
                     prices={'month': {'chf': 1200, 'eur': 1100}})
    accept_validated_catalogue_snapshot(app='sample', scope='offers', revision=2, content={'offers': offers})
    summary = contract_summary(contract)
    assert summary['plan_name'] == 'Offer'
    assert summary['next_charge']['amount_cents'] == amount
    assert summary['next_charge']['currency'] == currency
    assert summary['next_charge']['token_allowance'] == 20


@pytest.mark.django_db
def test_legacy_contract_summary_remains_config_based(tmp_path, settings, django_user_model):
    settings.DCM_BILLING_APP = 'sample'
    settings.DCM_BILLING_FILE = tmp_path / 'billing.yaml'
    settings.DCM_BILLING_FILE.write_text(yaml.safe_dump({'app': 'sample', 'currency': 'chf', 'token_rates': {},
        'plans': [{'key': 'legacy', 'kind': 'subscription', 'name': 'Legacy', 'amount_cents': 700,
                   'interval': 'month', 'token_allowance': 10, 'tax_code': 'tx'}]}))
    user = django_user_model.objects.create_user(username='legacy')
    now = timezone.now()
    purchase = Purchase.objects.create(user=user, kind='subscription', plan_key='legacy',
        stripe_object_id='sub_legacy', amount_paid_cents=750, currency='chf', purchased_at=now)
    contract = Contract.objects.create(user=user, app='sample', kind='subscription', plan_key='legacy',
        purchase=purchase, stripe_object_id='sub_legacy', initial_term_end=now)
    summary = contract_summary(contract)
    assert contract.published_price_id is None
    assert summary['plan_name'] == 'Legacy'
    assert summary['next_charge']['amount_cents'] == 700
    assert summary['next_charge']['currency'] == 'chf'


@pytest.mark.django_db(transaction=True)
def test_migration_preserves_existing_contract(django_user_model):
    user = django_user_model.objects.create_user(username='old-contract')
    try:
        executor = MigrationExecutor(connection)
        executor.migrate([('dcm_billing', '0010_ai_metering')])
        apps = executor.loader.project_state([('dcm_billing', '0010_ai_metering')]).apps
        old = apps.get_model('dcm_billing', 'Contract').objects.create(
            user_id=user.pk, app='sample', kind='subscription', plan_key='legacy', stripe_object_id='sub_old')
        MigrationExecutor(connection).migrate([('dcm_billing', '0011_published_catalogue')])
        contract = Contract.objects.get(pk=old.pk)
        assert contract.published_price_id is None
        assert contract.plan_key == 'legacy'
    finally:
        call_command('migrate', run_syncdb=True, verbosity=0)
