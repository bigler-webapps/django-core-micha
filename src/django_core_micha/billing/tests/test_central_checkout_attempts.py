import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import close_old_connections, connection
from django.test import RequestFactory

from django_core_micha.billing import central_payments
from django_core_micha.billing.models import CheckoutAttempt, PublishedPriceIdentity
from django_core_micha.billing.tests.central_fakes import catalogue, install
from django_core_micha.billing.views import checkout

pytestmark = pytest.mark.django_db


def post(user, **changes):
    data = {"plan_key": "personal", "term": "month", "currency": "chf", "offer_revision": 1}
    data.update(changes)
    request = RequestFactory().post("/checkout", json.dumps(data), content_type="application/json")
    request.user = user
    response = checkout(request)
    return response.status_code, json.loads(response.content)


def test_preflight_and_binding(catalogue, settings, monkeypatch, django_user_model):
    fake = install(monkeypatch, settings)
    user = django_user_model.objects.create_user(username="binding")
    for changes in ({"offer_revision": 2}, {"offer_revision": "1"}, {"currency": "usd"},
                    {"term": "year", "currency": "eur"}):
        assert post(user, **changes)[0] == 400
    identity = PublishedPriceIdentity.objects.get(offer_key="personal", term="month", currency="chf")
    ref = identity.price_ref
    PublishedPriceIdentity.objects.filter(pk=identity.pk).update(price_ref="tampered")
    assert post(user)[0] == 400
    PublishedPriceIdentity.objects.filter(pk=identity.pk).update(price_ref=ref)
    assert not fake.calls
    assert post(user)[0] == 200
    body = fake.calls[0][2]
    assert body == {"purchase_ref": CheckoutAttempt.objects.get().reference, "app": "sample",
        "environment": "test", "payer_ref": str(user.pk), "beneficiary": {"type": "personal", "id": str(user.pk)},
        "offer_key": "personal", "term": "month", "currency": "chf", "offer_revision": 1,
        "price_ref": ref, "amount_minor": 1000, "locale": None, "return_context": "published_personal"}


def test_same_selection_reuses_and_changed_selection_expires(catalogue, settings, monkeypatch, django_user_model):
    fake = install(monkeypatch, settings)
    user = django_user_model.objects.create_user(username="replace")
    assert post(user)[0] == 200
    first = CheckoutAttempt.objects.get()
    assert post(user)[0] == 200
    assert len(fake.sessions) == 1 and len(fake.calls) == 1
    assert post(user, term="year")[0] == 200
    first.refresh_from_db()
    assert first.status == "expired"
    assert fake.calls[1][1:3] == ("/v1/checkouts/expire", {"purchase_ref": first.reference})
    assert len(fake.sessions) == 2 and CheckoutAttempt.objects.count() == 2


@pytest.mark.parametrize("changes", [{"plan_key": "tokens", "term": "once"}, {}])
def test_repeat_paid_purchase_without_client_key(catalogue, settings, monkeypatch, django_user_model, changes):
    from django_core_micha.billing.payment_delivery import apply_delivery
    fake = install(monkeypatch, settings)
    user = django_user_model.objects.create_user(username="repeat")
    assert post(user, **changes)[0] == 200
    first = CheckoutAttempt.objects.get()
    identity = PublishedPriceIdentity.objects.get(price_ref=first.stripe_price_id)
    payload = {"version": 1, "delivery_id": "paid", "app": "sample", "environment": "test",
        "purchase_ref": first.reference, "contract_ref": "repeat-contract", "sequence": 1,
        "kind": "payment_confirmed", "payer_ref": str(user.pk),
        "beneficiary": {"type": "personal", "id": str(user.pk)},
        "price": {"offer_key": identity.offer_key, "term": identity.term, "currency": identity.currency,
                  "offer_revision": 1, "price_ref": identity.price_ref, "amount_minor": identity.amount_minor},
        "term_start": "2020-01-01T00:00:00+00:00", "term_end": "2020-02-01T00:00:00+00:00",
        "payment_ref": "repeat-payment", "amount_paid_minor": identity.amount_minor,
        "currency": identity.currency, "occurred_at": "2020-01-01T00:00:00+00:00"}
    assert apply_delivery(payload) == "applied"
    if not changes:
        ended = {**payload, "delivery_id": "ended", "sequence": 2, "kind": "entitlement_ended", "payment_ref": "end"}
        assert apply_delivery(ended) == "applied"
    assert post(user, **changes)[0] == 200
    assert post(user, **changes)[0] == 200
    assert CheckoutAttempt.objects.count() == 2
    assert len(fake.sessions) == 2


def test_unknown_outcome_reuses_exact_body_and_rejects_changed_input(catalogue, settings, monkeypatch, django_user_model):
    fake = install(monkeypatch, settings)
    settings.STRIPE_SECRET_KEY = "synthetic-key"
    user = django_user_model.objects.create_user(username="uncertain")
    def uncertain(*args):
        fake(*args)
        raise TimeoutError()
    monkeypatch.setattr(central_payments, "_transport", uncertain)
    monkeypatch.setattr("django_core_micha.billing.config.load_checkout_contexts", lambda: ({"test": {}}, None))
    binding = {"context": "test", "idempotency_key": "same-key-12345678"}
    assert post(user, **binding) == (502, {"detail": "payments_unavailable"})
    attempt = CheckoutAttempt.objects.get()
    assert attempt.status == "open" and not attempt.stripe_session_id
    assert post(user, term="year", **binding) == (409, {"detail": "idempotency_key_reused"})
    assert len(fake.calls) == 1
    monkeypatch.setattr(central_payments, "_transport", fake)
    assert post(user, **binding)[0] == 200
    assert fake.calls[0][2] == fake.calls[1][2]
    assert fake.calls[0][2]["purchase_ref"] == attempt.reference
    assert len(fake.sessions) == 1 and CheckoutAttempt.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_personal_checkout_is_serialized(catalogue, settings, monkeypatch, django_user_model):
    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL row locking")
    fake = install(monkeypatch, settings)
    user = django_user_model.objects.create_user(username="race")
    def run(_):
        close_old_connections()
        try:
            return post(user)
        finally:
            close_old_connections()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, range(2)))
    assert results[0] == results[1] and results[0][0] == 200
    assert len(fake.sessions) == 1 and CheckoutAttempt.objects.count() == 1


@pytest.mark.parametrize("kind", ["personal", "team"])
def test_uncertain_retry_after_new_catalogue_revision(catalogue, settings, monkeypatch, django_user_model, kind):
    from copy import deepcopy
    from django_core_micha.billing.offer_catalogue import accept_validated_catalogue_snapshot
    fake = install(monkeypatch, settings)
    user = django_user_model.objects.create_user(username=kind + "-revision")
    if kind == "personal":
        scope, revision, offer = "offers", 1, catalogue[1]
        changes = {}
    else:
        scope, revision = "packages", 2
        offer = {"key": "team", "kind": "team_package", "name": "Team", "tax_code": "tx",
                 "seats": 4, "term_months": 3, "token_allowance": 80, "prices": {"once": {"chf": 3000}}}
        accept_validated_catalogue_snapshot(app="sample", scope=scope, revision=revision, content={"offers": [offer]})
        changes = {"plan_key": "team", "term": "once", "offer_revision": revision}
    def uncertain(*args):
        fake(*args)
        raise TimeoutError()
    monkeypatch.setattr(central_payments, "_transport", uncertain)
    assert post(user, **changes)[0] == 502
    newer = deepcopy(offer)
    newer["prices"]["month" if kind == "personal" else "once"]["chf"] += 100
    accept_validated_catalogue_snapshot(app="sample", scope=scope, revision=revision + 1, content={"offers": [newer]})
    monkeypatch.setattr(central_payments, "_transport", fake)
    assert post(user, **changes)[0] == 200
    assert fake.calls[0][2] == fake.calls[1][2]
    assert CheckoutAttempt.objects.count() == 1
