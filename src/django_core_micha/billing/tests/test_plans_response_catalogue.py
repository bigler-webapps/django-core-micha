import json

import pytest
import yaml
from django.test import RequestFactory

from django_core_micha.billing.offer_catalogue import accept_validated_catalogue_snapshot
from django_core_micha.billing.views import me

pytestmark = pytest.mark.django_db


def plans_for(user):
    request = RequestFactory().get('/billing/me')
    request.user = user
    response = me(request)
    assert response.status_code == 200
    return json.loads(response.content)['plans']


def test_published_plans_response_has_explicit_prices_and_monthly_credits(tmp_path, settings, django_user_model):
    settings.DCM_BILLING_APP = 'sample'
    settings.DCM_BILLING_FILE = tmp_path / 'billing.yaml'
    settings.DCM_BILLING_FILE.write_text(yaml.safe_dump({'app': 'sample', 'catalogue': 'published', 'token_rates': {}}))
    common = {'kind': 'subscription', 'tax_code': 'tx'}
    offers = [dict(common, key='personal', name='Personal', token_allowance=20, monthly_allowance=30,
                   prices={'month': {'chf': 1000, 'eur': 900}, 'year': {'chf': 10000, 'eur': 8500}}),
              dict(common, key='chf_only', name='CHF only', token_allowance=10, prices={'month': {'chf': 700}}),
              dict(common, key='hidden', name='Hidden', token_allowance=10, available=False,
                   prices={'month': {'chf': 500}})]
    package = {'key': 'tokens', 'kind': 'token_package', 'name': 'Tokens', 'tax_code': 'tx',
               'tokens': 100, 'prices': {'once': {'chf': 500, 'eur': 450}}}
    accept_validated_catalogue_snapshot(app='sample', scope='offers', revision=7, content={'offers': offers})
    accept_validated_catalogue_snapshot(app='sample', scope='packages', revision=3, content={'offers': [package]})
    user = django_user_model.objects.create_user(username='plans-user')
    rows = plans_for(user)
    month, year = [row for row in rows if row['key'] == 'personal']
    assert month == {'key': 'personal', 'kind': 'subscription', 'name': 'Personal', 'amount_cents': 1000,
                     'token_allowance': 20, 'interval': 'month', 'prices': {'chf': 1000, 'eur': 900}, 'offer_revision': 7}
    assert year == {'key': 'personal', 'kind': 'subscription', 'name': 'Personal', 'amount_cents': 10000,
                    'token_allowance': 30, 'interval': 'year', 'prices': {'chf': 10000, 'eur': 8500},
                    'offer_revision': 7, 'cadence': 'monthly_installments', 'payment_interval': 'year',
                    'credit_interval': 'month', 'credit_per_month': 30}
    assert next(row for row in rows if row['key'] == 'tokens') == {
        'key': 'tokens', 'kind': 'token_package', 'name': 'Tokens', 'amount_cents': 500,
        'token_allowance': 0, 'tokens': 100, 'prices': {'chf': 500, 'eur': 450}, 'offer_revision': 3}
    assert next(row for row in rows if row['key'] == 'chf_only')['prices'] == {'chf': 700}
    assert not any(row['key'] == 'hidden' for row in rows)


def test_legacy_plans_response_keeps_its_shape(tmp_path, settings, django_user_model):
    settings.DCM_BILLING_APP = 'sample'
    settings.DCM_BILLING_FILE = tmp_path / 'billing.yaml'
    settings.DCM_BILLING_FILE.write_text(yaml.safe_dump({'app': 'sample', 'currency': 'usd', 'token_rates': {},
        'plans': [{'key': 'legacy', 'kind': 'subscription', 'name': 'Legacy', 'amount_cents': 1234,
                   'interval': 'month', 'token_allowance': 25, 'tax_code': 'tx'},
                  {'key': 'hidden', 'kind': 'subscription', 'name': 'Hidden', 'amount_cents': 500,
                   'interval': 'month', 'tax_code': 'tx', 'available': False}]}))
    user = django_user_model.objects.create_user(username='legacy-user')
    assert plans_for(user) == [{'key': 'legacy', 'kind': 'subscription', 'name': 'Legacy',
                                'amount_cents': 1234, 'token_allowance': 25, 'interval': 'month'}]
