"""Starting a central checkout: one subscription per account, currency and product validation."""
import json

import pytest
from django.test import RequestFactory

from django_core_micha.billing import views
from django_core_micha.billing.models import CheckoutAttempt
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.tests.purchase_support import make_user, purchase, setup_central

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path)


def _checkout(user, body):
    request = RequestFactory().post("/checkout/", data=json.dumps(body), content_type="application/json")
    request.user = user
    response = views.checkout(request)
    return response.status_code, json.loads(response.content)


def _subscribed(central, status):
    user = make_user()
    central.purchases = [purchase(user, status=status)]
    sync_purchases()
    central.calls.clear()
    return user


@pytest.mark.parametrize("status", ["pending", "active", "cancel_scheduled"])
def test_second_subscription_is_refused_before_any_call(central, status):
    user = _subscribed(central, status)
    assert _checkout(user, {"product_id": "personal", "currency": "chf"}) == (409, {"detail": "already_subscribed"})
    assert central.calls == []
    assert not CheckoutAttempt.objects.exists()


@pytest.mark.parametrize("status", ["ended", "refunded"])
def test_new_subscription_is_accepted_after_the_old_one_is_over(central, status):
    user = _subscribed(central, status)
    assert _checkout(user, {"product_id": "personal", "currency": "chf"})[0] == 200


def test_token_package_beside_an_active_subscription_is_accepted(central):
    user = _subscribed(central, "active")
    status, body = _checkout(user, {"product_id": "tokens-200", "currency": "chf"})
    assert (status, body) == (200, {"url": "https://pay.example.test/session"})
    assert central.paths == [("POST", "/v1/checkouts")]
    sent = central.calls[0][2]
    attempt = CheckoutAttempt.objects.get()
    assert (sent["purchase_ref"], sent["product_id"], sent["account_ref"], sent["currency"]) == (
        attempt.reference, "tokens-200", str(user.pk), "chf")


def test_refusal_of_the_service_passes_through(central):
    central.replies[("POST", "/v1/checkouts")] = (409, {"code": "already_subscribed"})
    status, body = _checkout(make_user(), {"product_id": "personal", "currency": "chf"})
    assert (status, body) == (409, {"detail": "already_subscribed"})


@pytest.mark.parametrize("currency", [{}, {"currency": None}, {"currency": "gbp"}, {"currency": "CHF"},
                                      {"currency": 5}])
def test_missing_or_invalid_currency_is_refused(central, currency):
    status, body = _checkout(make_user(), {"product_id": "personal", **currency})
    assert (status, body) == (400, {"detail": "invalid_currency"})
    assert central.calls == []


@pytest.mark.parametrize("product_id,currency", [("missing", "chf"), ("trial", "chf"), ("tokens-200", "eur"),
                                                 (7, "chf")])
def test_unknown_product_is_refused(central, product_id, currency):
    status, body = _checkout(make_user(), {"product_id": product_id, "currency": currency})
    assert (status, body) == (400, {"detail": "unknown_product"})
    assert central.calls == []


def test_operator_may_not_purchase(central):
    operator = make_user("operator", is_superuser=True)
    status, body = _checkout(operator, {"product_id": "personal", "currency": "chf"})
    assert (status, body) == (403, {"detail": "purchase_not_allowed"})
    assert central.calls == []
