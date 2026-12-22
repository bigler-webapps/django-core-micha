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
from django_core_micha.billing.tests.catalogue_support import seed_published_catalogue
from django_core_micha.billing.tests.test_published_fulfilment import sales, binding


@pytest.mark.django_db
@pytest.mark.parametrize('currency,amount', [('chf', 1000), ('eur', 900)])
def test_contract_retains_agreed_price_after_catalogue_changes(sales, monkeypatch, currency, amount):
    from datetime import datetime, timezone as utc
    from django_core_micha.billing.contracts import create_contract_for_purchase
    user, _, offers = sales
    metadata = binding(user, 'personal', currency)
    identity = PublishedPriceIdentity.objects.get(pk=metadata['price_identity'])
    start = datetime(2024, 1, 1, tzinfo=utc.utc)
    end = datetime(2024, 2, 1, tzinfo=utc.utc)
    purchase = Purchase.objects.create(user=user, kind='subscription', plan_key='personal',
        stripe_object_id='sub_agreed', amount_paid_cents=amount, currency=currency, purchased_at=start,
        term_start=start, term_end=end)
    contract, _ = create_contract_for_purchase(purchase, None, published_price=identity)
    assert contract.published_price_id == identity.pk
    assert contract.purchase.amount_paid_cents == amount
    offers[0].update(name='Changed', available=False, token_allowance=99,
                     prices={'month': {'chf': 1200, 'eur': 1100}})
    seed_published_catalogue(app='sample', scope='offers', revision=2, content={'offers': offers})
    summary = contract_summary(contract)
    assert summary['plan_name'] == 'Offer'
    assert summary['next_charge']['amount_cents'] == amount
    assert summary['next_charge']['currency'] == currency
    assert summary['next_charge']['token_allowance'] == 20


@pytest.mark.django_db
def test_a_withdrawal_of_a_central_contract_goes_to_review_and_never_to_stripe(sales, monkeypatch):
    from datetime import datetime, timezone as utc
    from django_core_micha.billing import contracts
    from django_core_micha.billing.models import Declaration
    user, _, _ = sales
    identity = PublishedPriceIdentity.objects.get(pk=binding(user, 'personal', 'chf')['price_identity'])
    start = datetime(2024, 1, 1, tzinfo=utc.utc)
    purchase = Purchase.objects.create(user=user, kind='subscription', plan_key='personal',
        stripe_object_id='sub_central', amount_paid_cents=1000, currency='chf', purchased_at=start,
        term_start=start, term_end=datetime(2024, 2, 1, tzinfo=utc.utc))
    contract, _ = contracts.create_contract_for_purchase(purchase, None, published_price=identity)
    declaration = Declaration.objects.create(app='sample', kind='withdrawal', channel='account', user=user,
        contract=contract, status='accepted', name='n', email='n@example.com', contract_hint=contract.reference)

    def forbidden(*args, **kwargs):
        raise AssertionError('a central contract must not reach Stripe')

    monkeypatch.setattr(contracts, '_stop_future_charges', forbidden)
    monkeypatch.setattr(contracts, 'retry_refund', forbidden)
    contracts._perform_withdrawal(declaration.pk)
    contract.refresh_from_db()
    declaration.refresh_from_db()
    assert (contract.needs_review, contract.review_reason) == (True, 'central_contract_requires_bco')
    assert declaration.status == 'needs_review'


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
