import json
from datetime import timedelta

import pytest
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.billing import stripe_service
from django_core_micha.billing.models import PublishedPriceIdentity, Subscription
from django_core_micha.billing.offer_catalogue import accept_validated_catalogue_snapshot
from django_core_micha.billing.views import checkout
from django_core_micha.billing.tests.central_fakes import catalogue, install

pytestmark = pytest.mark.django_db


def post(user, payload):
    request = RequestFactory().post('/checkout', data=json.dumps(payload), content_type='application/json')
    request.user = user
    response = checkout(request)
    return response.status_code, json.loads(response.content)


def test_old_price_stays_on_subscription_but_new_checkout_needs_latest_revision(catalogue, django_user_model, monkeypatch, settings):
    _, offer = catalogue
    fake = install(monkeypatch, settings)
    user = django_user_model.objects.create_user(username='existing-customer')
    original = PublishedPriceIdentity.objects.get(offer_key='personal', term='month', currency='chf')
    sub = Subscription.objects.create(user=user, plan_key='personal', status='active', stripe_subscription_id='sub_old',
        stripe_price_id=original.price_ref, current_period_end=timezone.now() + timedelta(days=20))
    offer['prices']['month']['chf'] = 1300
    accept_validated_catalogue_snapshot(app='sample', scope='offers', revision=2, content={'offers': [offer]})
    base = {'plan_key': 'personal', 'term': 'month', 'currency': 'chf'}
    assert post(user, {**base, 'offer_revision': 1}) == (400, {'detail': 'stale_offer_revision'})
    assert post(user, base) == (400, {'detail': 'invalid_offer_revision'})
    sub.refresh_from_db()
    original.refresh_from_db()
    assert sub.stripe_price_id == original.price_ref
    assert original.amount_minor == 1000 and original.catalogue.revision == 1
    assert PublishedPriceIdentity.objects.get(catalogue__revision=2, offer_key='personal', term='month', currency='chf').amount_minor == 1300
    assert not fake.sessions


def test_midterm_plan_interval_and_currency_changes_are_denied(catalogue, django_user_model, monkeypatch, settings):
    _, offer = catalogue
    fake = install(monkeypatch, settings)
    second = dict(offer, key='other', name='Other')
    accept_validated_catalogue_snapshot(app='sample', scope='offers', revision=2, content={'offers': [offer, second]})
    user = django_user_model.objects.create_user(username='active-customer')
    original = PublishedPriceIdentity.objects.get(catalogue__revision=2, offer_key='personal', term='month', currency='chf')
    Subscription.objects.create(user=user, plan_key='personal', status='active', stripe_subscription_id='sub_active',
        stripe_price_id=original.price_ref, current_period_end=timezone.now() + timedelta(days=20))
    for key, term, currency in [('other', 'month', 'chf'), ('personal', 'year', 'chf'), ('personal', 'month', 'eur')]:
        assert post(user, {'plan_key': key, 'term': term, 'currency': currency, 'offer_revision': 2}) == (
            400, {'detail': 'personal_subscription_active'})
    assert not fake.sessions
