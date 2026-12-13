import json

import pytest
from django.test import RequestFactory

from django_core_micha.billing.central_payments import CentralPaymentClient, CentralRefused, CentralUnavailable
from django_core_micha.billing.models import CheckoutAttempt, PublishedPriceIdentity
from django_core_micha.billing.offer_catalogue import accept_validated_catalogue_snapshot
from django_core_micha.billing.views import checkout
from django_core_micha.billing.tests.central_fakes import catalogue, install

pytestmark = pytest.mark.django_db


def test_client_headers_and_errors(settings, monkeypatch):
    fake = install(monkeypatch, settings)
    client = CentralPaymentClient("sample")
    payload = {"purchase_ref": "purchase-1", "app": "sample", "environment": "test"}
    assert client.create_checkout(payload)["provider_ref"] == "provider-purchase-1"
    method, path, body, headers, timeout = fake.calls[0]
    assert (method, path, body, timeout) == ("POST", "/v1/checkouts", payload, 10)
    assert headers["Authorization"] == "Bearer synthetic-token"
    assert headers["X-BCO-App"] == "sample" and headers["X-BCO-Environment"] == "test"
    with pytest.raises(CentralRefused) as exc:
        client.create_checkout(dict(payload, currency="eur"))
    assert exc.value.code == "idempotency_key_reused" and exc.value.status == 409
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", lambda *args: (503, {}))
    with pytest.raises(CentralUnavailable):
        client.create_checkout(payload)


def test_acceptance_creates_stable_opaque_identities(catalogue):
    _, offer = catalogue
    old = list(PublishedPriceIdentity.objects.order_by("pk").values_list("price_ref", flat=True))
    assert len(old) == 5 and all(ref.startswith("dcmp_") for ref in old)
    accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=1, content={"offers": [offer]})
    assert old == list(PublishedPriceIdentity.objects.order_by("pk").values_list("price_ref", flat=True))


def test_checkout_retry_and_preflight(catalogue, monkeypatch, settings, django_user_model):
    fake = install(monkeypatch, settings)
    settings.STRIPE_SECRET_KEY = "synthetic-key"
    user = django_user_model.objects.create_user(username="central-user")
    def post(**changes):
        data = {"plan_key": "personal", "term": "month", "currency": "eur", "offer_revision": 1}
        data.update(changes)
        request = RequestFactory().post("/checkout", json.dumps(data), content_type="application/json")
        request.user = user
        return checkout(request)
    assert post(offer_revision=2).status_code == 400
    assert post(currency="usd").status_code == 400
    assert post(term="year", currency="eur").status_code == 400
    assert not fake.calls
    assert post().status_code == 200
    assert post().status_code == 200
    assert len(fake.sessions) == 1 and CheckoutAttempt.objects.count() == 1
    body = fake.calls[0][2]
    assert body["payer_ref"] == str(user.pk) and body["beneficiary"] == {"type": "personal", "id": str(user.pk)}
    assert body["amount_minor"] == 900 and body["price_ref"].startswith("dcmp_")


def test_timeout_and_refusal_are_mapped_at_checkout(catalogue, monkeypatch, settings, django_user_model):
    install(monkeypatch, settings)
    settings.STRIPE_SECRET_KEY = "synthetic-key"
    user = django_user_model.objects.create_user(username="central-errors")
    def post():
        request = RequestFactory().post("/checkout", json.dumps({"plan_key": "personal", "term": "month",
            "currency": "chf", "offer_revision": 1}), content_type="application/json")
        request.user = user
        response = checkout(request)
        return response.status_code, json.loads(response.content)
    def timeout(*args):
        raise TimeoutError()
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", timeout)
    assert post() == (502, {"detail": "payments_unavailable"})
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", lambda *args: (503, {}))
    assert post() == (502, {"detail": "payments_unavailable"})
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", lambda *args: (422, {"code": "policy_refused"}))
    assert post() == (422, {"detail": "policy_refused"})
