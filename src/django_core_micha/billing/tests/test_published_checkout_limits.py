import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.test import RequestFactory
from django.utils import timezone

from django_core_micha.billing import stripe_service
from django_core_micha.billing.models import Subscription
from django_core_micha.billing.views import checkout
from django_core_micha.billing.tests.central_fakes import catalogue, install

pytestmark = pytest.mark.django_db


def test_paid_period_blocks_personal_but_not_packages(catalogue, monkeypatch, settings, django_user_model):
    fake = install(monkeypatch, settings)
    user = django_user_model.objects.create_user(username="limit-user")
    from django_core_micha.billing.models import BillingCustomer
    BillingCustomer.objects.create(user=user, stripe_customer_id="cus_test")
    sub = Subscription.objects.create(user=user, plan_key="personal", stripe_subscription_id="sub-limit",
        status="active", current_period_end=timezone.now() + timedelta(days=1), cancel_at_period_end=True)
    def post(key, term, currency):
        request = RequestFactory().post("/checkout", data=json.dumps({"plan_key": key, "term": term,
            "currency": currency, "offer_revision": 1}), content_type="application/json")
        request.user = user
        response = checkout(request)
        return response.status_code, json.loads(response.content)
    for status in ("active", "trialing", "past_due"):
        sub.status = status
        sub.save(update_fields=("status",))
        assert post("personal", "month", "eur") == (400, {"detail": "personal_subscription_active"})
    assert not fake.sessions
    assert post("tokens", "once", "chf")[0] == 200
    sub.status = "active"
    sub.current_period_end = timezone.now() - timedelta(seconds=1)
    sub.save(update_fields=("status", "current_period_end"))
    assert post("personal", "month", "eur")[0] == 200
