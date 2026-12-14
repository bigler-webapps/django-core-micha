import json

import pytest
from django.test import RequestFactory
from django.core.exceptions import PermissionDenied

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


@pytest.mark.django_db(transaction=True)
def test_current_purchase_permission_controls_personal_and_project_retries(catalogue, monkeypatch, settings, django_user_model):
    from django_core_micha.billing.effective import store_billing_snapshot
    from django_core_micha.billing.object_checkout import start_object_checkout

    fake = install(monkeypatch, settings)
    settings.DCM_BILLING_OPERATOR_ATTESTATION = None
    user = django_user_model.objects.create_user(username="policy-buyer")
    def snapshot(scope, key, revision, payload, revoked=False):
        store_billing_snapshot(app="sample", scope_type=scope, scope_key=key,
            revision=revision, revoked=revoked, payload=payload)
    def post(revision=1):
        request = RequestFactory().post("/checkout", json.dumps({"plan_key": "personal", "term": "month",
            "currency": "chf", "offer_revision": revision, "group": "operator"}), content_type="application/json")
        request.user = user
        return checkout(request)
    with pytest.raises(PermissionDenied):
        post()
    assert not fake.calls
    snapshot("group", "user", 1, {"purchase_allowed": True})
    snapshot("account", str(user.pk), 1, {"group": "user"})
    offer = {"key": "project", "kind": "object_subscription", "name": "Project", "tax_code": "tx",
             "member_limit": 5, "prices": {"month": {"chf": 1000}}}
    accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=2, content={"offers": [catalogue[1], offer]})
    assert post(2).status_code == 200
    assert fake.calls[-1][2]["payer_ref"] == str(user.pk)
    assert fake.calls[-1][2]["beneficiary"] == {"type": "personal", "id": str(user.pk)}
    args = dict(user=user, object_key="project-1", plan_key="project", idempotency_key="a" * 16,
        authorize=lambda u, k: True, success_url="https://app.test/ok", cancel_url="https://app.test/no",
        term="month", currency="chf", offer_revision=2)
    start_object_checkout(**args)
    assert fake.calls[-1][2]["payer_ref"] == str(user.pk)
    assert fake.calls[-1][2]["beneficiary"] == {"type": "project", "id": "project-1"}
    calls = len(fake.calls)
    snapshot("account", str(user.pk), 2, {}, revoked=True)
    with pytest.raises(PermissionDenied):
        post(2)
    with pytest.raises(PermissionDenied):
        start_object_checkout(**args)
    assert len(fake.calls) == calls


@pytest.mark.django_db(transaction=True)
def test_revocation_serializes_with_checkout(catalogue, monkeypatch, settings, django_user_model):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from django.db import close_old_connections, connection
    from django_core_micha.billing.effective import store_billing_snapshot

    if connection.vendor != "postgresql":
        pytest.skip("row locking requires PostgreSQL")
    fake = install(monkeypatch, settings)
    settings.DCM_BILLING_OPERATOR_ATTESTATION = None
    user = django_user_model.objects.create_user(username="concurrent-buyer")
    def store(scope, key, revision, payload, revoked=False):
        store_billing_snapshot(app="sample", scope_type=scope, scope_key=key,
            revision=revision, revoked=revoked, payload=payload)
    store("group", "user", 1, {"purchase_allowed": True})
    store("account", str(user.pk), 1, {"group": "user"})
    entered, release, revoked = Event(), Event(), Event()
    def transport(*args):
        entered.set()
        assert release.wait(10)
        return fake(*args)
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", transport)
    def purchase():
        close_old_connections()
        try:
            request = RequestFactory().post("/checkout", json.dumps({"plan_key": "personal", "term": "month",
                "currency": "chf", "offer_revision": 1}), content_type="application/json")
            request.user = user
            return checkout(request).status_code
        finally:
            close_old_connections()
    def revoke():
        close_old_connections()
        try:
            store("account", str(user.pk), 2, {}, revoked=True)
            revoked.set()
        finally:
            close_old_connections()
    with ThreadPoolExecutor(max_workers=2) as pool:
        purchase_job = pool.submit(purchase)
        assert entered.wait(10)
        revoke_job = pool.submit(revoke)
        try:
            assert not revoked.wait(0.2)
        finally:
            release.set()
        assert purchase_job.result(timeout=10) == 200
        revoke_job.result(timeout=10)
    with pytest.raises(PermissionDenied):
        purchase()
    assert len(fake.calls) == 1


@pytest.mark.django_db(transaction=True)
def test_central_permission_is_required_without_feature_mapper(catalogue, monkeypatch, settings, django_user_model):
    from django_core_micha.billing.effective import store_billing_snapshot
    fake = install(monkeypatch, settings)
    settings.DCM_BILLING_OPERATOR_ATTESTATION = None
    settings.DCM_BILLING_PLAN_FEATURES = None
    user = django_user_model.objects.create_user(username="no-mapper")
    request = RequestFactory().post("/checkout", json.dumps({"plan_key": "personal", "term": "month",
        "currency": "chf", "offer_revision": 1}), content_type="application/json")
    request.user = user
    with pytest.raises(PermissionDenied):
        checkout(request)
    from django_core_micha.billing.object_checkout import start_object_checkout
    project = {"key": "project", "kind": "object_subscription", "name": "Project", "tax_code": "tx",
        "member_limit": 5, "prices": {"month": {"chf": 1000}}}
    accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=2, content={"offers": [catalogue[1], project]})
    args = dict(user=user, object_key="p", plan_key="project", idempotency_key="b" * 16,
        authorize=lambda u, k: True, success_url="https://app.test/ok", cancel_url="https://app.test/no",
        term="month", currency="chf", offer_revision=2)
    with pytest.raises(PermissionDenied):
        start_object_checkout(**args)
    assert not fake.calls
    request = RequestFactory().post("/checkout", json.dumps({"plan_key": "personal", "term": "month",
        "currency": "chf", "offer_revision": 2}), content_type="application/json")
    request.user = user
    store_billing_snapshot(app="sample", scope_type="group", scope_key="user", revision=1,
        revoked=False, payload={"purchase_allowed": True})
    store_billing_snapshot(app="sample", scope_type="account", scope_key=str(user.pk), revision=1,
        revoked=False, payload={"group": "user"})
    assert checkout(request).status_code == 200
    start_object_checkout(**args)
    count = len(fake.calls)
    store_billing_snapshot(app="sample", scope_type="account", scope_key=str(user.pk), revision=2,
        revoked=True, payload={})
    with pytest.raises(PermissionDenied):
        checkout(request)
    with pytest.raises(PermissionDenied):
        start_object_checkout(**args)
    assert len(fake.calls) == count


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("subject", ["personal", "project"])
def test_revocation_between_attempt_and_checkout(catalogue, monkeypatch, settings, django_user_model, subject):
    from django_core_micha.billing import effective
    from django_core_micha.billing.object_checkout import start_object_checkout

    fake = install(monkeypatch, settings)
    settings.DCM_BILLING_OPERATOR_ATTESTATION = None
    user = django_user_model.objects.create_user(username="synthetic-revocation")
    def store(scope, key, revision, payload, revoked=False):
        effective.store_billing_snapshot(app="sample", scope_type=scope, scope_key=key,
            revision=revision, revoked=revoked, payload=payload)
    store("group", "user", 1, {"purchase_allowed": True})
    store("account", str(user.pk), 1, {"group": "user"})
    project = {"key": "project", "kind": "object_subscription", "name": "Project", "tax_code": "tx",
        "member_limit": 5, "prices": {"month": {"chf": 1000}}}
    accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=2, content={"offers": [catalogue[1], project]})
    calls = []
    def check(**kwargs):
        calls.append(True)
        if len(calls) == 2:
            store("account", str(user.pk), 2, {}, revoked=True)
        return effective.require_purchase_permission(**kwargs)
    module = "published_checkout" if subject == "personal" else "central_object_checkout"
    monkeypatch.setattr(f"django_core_micha.billing.{module}.require_purchase_permission", check, raising=False)
    if subject == "personal":
        # The personal path imports the function inside the checkout call.
        original = effective.require_purchase_permission
        def personal_check(**kwargs):
            calls.append(True)
            if len(calls) == 2:
                store("account", str(user.pk), 2, {}, revoked=True)
            return original(**kwargs)
        monkeypatch.setattr(effective, "require_purchase_permission", personal_check)
        request = RequestFactory().post("/checkout", json.dumps({"plan_key": "personal", "term": "month",
            "currency": "chf", "offer_revision": 2}), content_type="application/json")
        request.user = user
        with pytest.raises(PermissionDenied):
            checkout(request)
    else:
        with pytest.raises(PermissionDenied):
            start_object_checkout(user=user, object_key="synthetic-project", plan_key="project", idempotency_key="c" * 16,
                authorize=lambda u, k: True, success_url="https://app.test/ok", cancel_url="https://app.test/no",
                term="month", currency="chf", offer_revision=2)
    assert len(calls) == 2 and not fake.calls
