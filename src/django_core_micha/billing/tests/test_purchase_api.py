"""The app API of the central purchase path, through the billing URLs."""
import json
from datetime import timedelta

import pytest
from django.test import Client

from django_core_micha.billing.models import CentralPurchase, TrialActivation
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.tests.purchase_support import (
    PREFIX, make_user, purchase, setup_central, use_billing_urls,
)
from django_core_micha.ai_policy.tests.ai_config_support import PRICE

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    fake = setup_central(monkeypatch, settings, tmp_path)
    use_billing_urls(settings)
    return fake


def _client(user=None, **options):
    client = Client(**options)
    if user is not None:
        client.force_login(user)
    return client


def _post(client, path, body=None):
    return client.post(PREFIX + path, data=json.dumps(body or {}), content_type="application/json")


def _me(user):
    response = _client(user).get(PREFIX + "me/")
    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    return response.json()


def _assert_offer(body):
    assert body["usage_state"]["group"] == "user"
    assert body["usage_state"]["pays_with_tokens"] is True
    catalogue = {row["id"]: row for row in body["catalogue"]}
    assert set(catalogue) == {"personal", "tokens-200", "trial"}
    assert catalogue["personal"]["prices"] == {"chf": 1000, "usd": 1100, "eur": 900}
    assert catalogue["personal"]["features"] == ["export"]
    assert catalogue["tokens-200"]["tokens"] == 200
    assert catalogue["trial"]["duration_days"] == 7
    assert body["price_card"] == {"m-std": PRICE}


def test_me_of_a_user_without_purchase_and_trial(central):
    body = _me(make_user())
    _assert_offer(body)
    assert body["balance"] == 0
    assert body["purchases"] == []
    assert body["trial"] == {"state": "available"}


def test_me_of_a_user_with_a_purchase(central):
    user = make_user()
    item = purchase(user)
    central.purchases = [item, purchase(make_user("other"), "not-mine")]
    sync_purchases()
    body = _me(user)
    _assert_offer(body)
    assert body["balance"] == 100
    row = CentralPurchase.objects.get(purchase_id="p-1")
    assert body["purchases"] == [{"id": "p-1", "kind": "personal_monthly", "status": "active",
                                  "period_end": row.period_end.isoformat(), "product_id": "personal",
                                  "currency": None, "amount_minor": None, "refunded_at": None,
                                  "renewal_failed_at": None,
                                  "access_until": (row.period_end + timedelta(days=2)).isoformat()}]
    assert body["trial"] == {"state": "available"}


def test_me_of_a_user_with_a_trial(central):
    user = make_user()
    assert _post(_client(user), "trial/").status_code == 200
    body = _me(user)
    _assert_offer(body)
    assert body["balance"] == 50
    assert body["purchases"] == []
    assert body["trial"] == {"state": "active", "ends_at": TrialActivation.objects.get().ends_at.isoformat(),
                             "tokens_remaining": 50}


def test_checkout_and_its_attempt_until_the_purchase_arrives(central):
    user = make_user()
    client = _client(user)
    response = _post(client, "checkout/", {"product_id": "personal", "currency": "chf"})
    assert response.status_code == 200
    reference = central.calls[0][2]["purchase_ref"]
    body = response.json()
    assert body["url"] == "https://pay.example.test/session"  # the reference comes back with the checkout
    assert (body["attempt"]["reference"], body["attempt"]["status"]) == (reference, "open")

    attempt = client.get(f"{PREFIX}checkout/attempts/{reference}/").json()
    assert attempt["url"] == "https://pay.example.test/session"
    assert (attempt["attempt"]["reference"], attempt["attempt"]["status"]) == (reference, "open")
    assert _client(make_user("stranger")).get(f"{PREFIX}checkout/attempts/{reference}/").status_code == 404

    from django.core.cache import cache
    cache.clear()  # the poll of the attempt is throttled to one pull in ten seconds
    central.purchases = [purchase(user)]  # paid; the view's own pull picks it up
    attempt = client.get(f"{PREFIX}checkout/attempts/{reference}/").json()
    assert attempt["attempt"]["status"] == "paid"
    assert attempt["url"] is None


@pytest.mark.parametrize("path", [
    "contracts/", "contracts/ref/cancel/", "contracts/ref/withdraw/", "withdrawal/", "withdrawal/1/",
    "withdrawal/1/preview/", "portal/",
])
def test_removed_routes_answer_404(central, path):
    client = _client(make_user())
    assert client.get(PREFIX + path).status_code == 404
    assert _post(client, path).status_code == 404


def test_cancel_and_resume_through_the_urls(central):
    user = make_user()
    item = purchase(user)
    central.purchases = [item]
    sync_purchases()
    central.replies[("POST", "/v1/purchases/p-1/cancel")] = (200, dict(item, status="cancel_scheduled"))
    central.replies[("POST", "/v1/purchases/p-1/resume")] = (200, item)
    client = _client(user)
    response = _post(client, "purchases/p-1/cancel/")
    assert (response.status_code, response.json()["status"]) == (200, "cancel_scheduled")
    response = _post(client, "purchases/p-1/resume/")
    assert (response.status_code, response.json()["status"]) == (200, "active")

    central.replies[("POST", "/v1/purchases/p-1/resume")] = (409, {"code": "not_scheduled"})
    response = _post(client, "purchases/p-1/resume/")
    assert (response.status_code, response.json()) == (409, {"detail": "not_scheduled"})


@pytest.mark.parametrize("action", ["cancel", "resume"])
def test_another_users_purchase_answers_404(central, action):
    central.purchases = [purchase(make_user("owner"))]
    sync_purchases()
    central.calls.clear()
    response = _post(_client(make_user("stranger")), f"purchases/p-1/{action}/")
    assert (response.status_code, response.json()) == (404, {"detail": "purchase_not_found"})
    assert central.calls == []


MUTATIONS = ["trial/", "purchases/p-1/cancel/", "purchases/p-1/resume/"]


@pytest.mark.parametrize("path", MUTATIONS)
def test_mutations_require_authentication(central, path):
    assert _post(_client(), path).status_code == 401
    assert central.calls == []
    assert not TrialActivation.objects.exists()


@pytest.mark.parametrize("path", MUTATIONS)
def test_mutations_are_csrf_protected(central, path):
    user = make_user()
    central.purchases = [purchase(user)]
    sync_purchases()
    central.calls.clear()
    assert _post(_client(user, enforce_csrf_checks=True), path).status_code == 403
    assert central.calls == []
    assert not TrialActivation.objects.exists()
