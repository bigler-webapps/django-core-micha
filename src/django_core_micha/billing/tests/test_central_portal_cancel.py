import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.test import RequestFactory

from django_core_micha.billing.models import BillingCustomer, Contract
from django_core_micha.billing.payment_delivery import apply_delivery
from django_core_micha.billing.tests.central_fakes import catalogue
from django_core_micha.billing.tests.test_payment_delivery import sale
from django_core_micha.billing.views import portal

pytestmark = pytest.mark.django_db


def request(user, body):
    req = RequestFactory().post('/portal/', data=json.dumps(body), content_type='application/json')
    req.user = user
    return req


def test_portal_is_scoped_to_payer_and_registered_return(sale, monkeypatch, settings, django_user_model):
    first, attempt, _ = sale()
    assert apply_delivery(first) == 'applied'
    contract = Contract.objects.get()
    settings.DCM_BILLING_PORTAL_RETURN_URL = 'https://app.example.test/billing'
    call = Mock(return_value={'url': 'https://bco.example.test/portal'})
    monkeypatch.setattr('django_core_micha.billing.central_payments.CentralPaymentClient.portal', call)
    other = django_user_model.objects.create_user(username='project-admin')
    body = {'contract_reference': contract.reference, 'return_url': 'https://attacker.test/'}
    assert portal(request(other, body)).status_code == 403
    call.assert_not_called()
    response = portal(request(attempt.user, body))
    assert response.status_code == 200
    assert json.loads(response.content)['url'] == 'https://bco.example.test/portal'
    call.assert_called_once_with(str(attempt.user_id), contract.stripe_object_id, settings.DCM_BILLING_PORTAL_RETURN_URL)


def test_portal_unavailable(sale, monkeypatch):
    from django_core_micha.billing.central_payments import CentralUnavailable
    first, attempt, _ = sale()
    assert apply_delivery(first) == 'applied'
    monkeypatch.setattr('django_core_micha.billing.central_payments.CentralPaymentClient.portal', Mock(side_effect=CentralUnavailable()))
    response = portal(request(attempt.user, {'contract_reference': Contract.objects.get().reference}))
    assert response.status_code == 502
    assert json.loads(response.content)['detail'] == 'payments_unavailable'


def test_legacy_portal_unchanged(monkeypatch, settings, django_user_model):
    monkeypatch.setattr('django_core_micha.billing.config.central_payments_enabled', lambda: False)
    user = django_user_model.objects.create_user(username='legacy-payer')
    BillingCustomer.objects.create(user=user, stripe_customer_id='cus-legacy')
    create = Mock(return_value=SimpleNamespace(url='https://stripe.example.test/portal'))
    monkeypatch.setattr('django_core_micha.billing.stripe_service._stripe', lambda: SimpleNamespace(billing_portal=SimpleNamespace(Session=SimpleNamespace(create=create))))
    settings.DCM_BILLING_PORTAL_RETURN_URL = 'https://app.example.test/billing'
    assert portal(request(user, {})).status_code == 200
    create.assert_called_once_with(customer='cus-legacy', return_url=settings.DCM_BILLING_PORTAL_RETURN_URL)
