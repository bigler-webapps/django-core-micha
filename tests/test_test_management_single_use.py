import uuid
from unittest.mock import patch

import pytest
from django.test import override_settings

from django_core_micha.test_management import activation
from django_core_micha.test_management.models import TestAccount, TestFixture, TestRun
from tests.test_test_management import FakeAdapter, ISOLATION, INSTANCE, TOKEN, client


class SingleUseAdapter(FakeAdapter):
    supports_single_use = True

    def revoke_single_use_run(self, *, run):
        TestAccount.objects.filter(run=run).update(user_ref="revoked-session")
        return {"revoked": True}


CONFIG = {**ISOLATION, "TEST_MANAGEMENT_SINGLE_USE_ENABLED": True,
          "TEST_MANAGEMENT_ADAPTER": "tests.test_test_management_single_use.SingleUseAdapter"}
URL = "/api/test-management/runs/"


def start(client, **extra):
    return client.post(URL, {"idempotency_key": "one", "mode": "single_use", "instance_id": INSTANCE, **extra}, format="json")


@pytest.mark.django_db
@override_settings(ROOT_URLCONF="tests.urls_test_management", **CONFIG)
def test_scope_opt_in_and_verified_activation(client, monkeypatch):
    assert start(client, instance_id=str(uuid.uuid4())).status_code == 403
    with override_settings(TEST_MANAGEMENT_SINGLE_USE_ENABLED=False):
        assert start(client).status_code == 403
    with patch.object(SingleUseAdapter, "supports_single_use", False):
        assert start(client).status_code == 403
    monkeypatch.setattr(activation, "validate_configuration", lambda: (_ for _ in ()).throw(activation.TestManagementError("unverified", "unverified")))
    assert start(client).status_code == 403
    assert not TestRun.objects.exists()


@pytest.mark.django_db
@override_settings(ROOT_URLCONF="tests.urls_test_management", **CONFIG)
def test_revocation_retention_and_non_reuse(client):
    created = start(client)
    assert created.status_code == 201
    run = created.data["handle"]
    account = client.post(f"{URL}{run}/accounts/", {"idempotency_key": "a", "template": "fake", "synthetic_identity": {}, "password": "long-password-123"}, format="json").data["handle"]
    fixture = client.post(f"{URL}{run}/fixtures/", {"idempotency_key": "f", "name": "fake"}, format="json").data["handle"]
    assert client.delete(f"{URL}{run}/accounts/{account}/").status_code == 409
    assert client.post(f"{URL}{run}/reset/", {}, format="json").status_code == 409
    assert start(client, idempotency_key="another").status_code == 409
    closed = client.post(f"{URL}{run}/close/", {}, format="json")
    assert closed.data["status"] == "pending_disposal"
    assert TestAccount.objects.get(handle=account).user_ref == "revoked-session"
    assert TestAccount.objects.get(handle=account).status == "revoked"
    assert TestFixture.objects.get(handle=fixture).status == "revoked"
    assert client.get(f"{URL}{run}/accounts/{account}/").status_code == 409
    assert client.post(f"{URL}{run}/recover/", {}, format="json").status_code == 409
    assert start(client, idempotency_key="another").status_code == 409
    assert client.post(URL, {"idempotency_key": "ordinary"}, format="json").status_code == 409


@pytest.mark.django_db
@override_settings(ROOT_URLCONF="tests.urls_test_management", **CONFIG)
def test_failed_close_rolls_back_revocation_and_can_only_retry_close(client):
    run = start(client).data["handle"]
    account = client.post(f"{URL}{run}/accounts/", {"idempotency_key": "a", "template": "fake", "synthetic_identity": {}, "password": "long-password-123"}, format="json").data["handle"]
    def fail(self, *, run):
        TestAccount.objects.filter(run=run).update(user_ref="revoked-session")
        return {"revoked": False}
    with patch.object(SingleUseAdapter, "revoke_single_use_run", fail):
        assert client.post(f"{URL}{run}/close/", {}, format="json").status_code == 500
    obj = TestRun.objects.get(handle=run)
    assert obj.status == "recoverable" and obj.recovery_reason == "cleanup"
    assert TestAccount.objects.get(handle=account).user_ref == "fake-user"
    assert client.post(f"{URL}{run}/recover/", {}, format="json").status_code == 409
    assert client.post(f"{URL}{run}/reset/", {}, format="json").status_code == 409
    assert client.post(f"{URL}{run}/close/", {}, format="json").data["status"] == "pending_disposal"


@pytest.mark.django_db
@override_settings(ROOT_URLCONF="tests.urls_test_management", **CONFIG)
def test_restart_requires_close_and_prior_ordinary_run_blocks_single_use(client):
    run = start(client).data["handle"]
    TestRun.objects.filter(handle=run).update(status="recoverable", recovery_reason="restart")
    assert client.post(f"{URL}{run}/recover/", {}, format="json").status_code == 409
    assert client.post(f"{URL}{run}/close/", {}, format="json").data["status"] == "pending_disposal"


@pytest.mark.django_db
@override_settings(ROOT_URLCONF="tests.urls_test_management", **CONFIG)
def test_ordinary_lifecycle_and_prior_run_block_single_use(client):
    run = client.post(URL, {"idempotency_key": "ordinary"}, format="json").data["handle"]
    assert client.post(f"{URL}{run}/reset/", {}, format="json").data["status"] == "reset"
    TestRun.objects.filter(handle=run).update(status="recoverable", recovery_reason="restart")
    assert client.post(f"{URL}{run}/recover/", {}, format="json").data["status"] == "active"
    assert client.post(f"{URL}{run}/close/", {}, format="json").data["status"] == "closed"
    assert start(client).status_code == 409


@pytest.mark.django_db
@override_settings(ROOT_URLCONF="tests.urls_test_management", **CONFIG)
def test_discovery_uses_verified_instance_id_over_adapter_value(client):
    conflicting_id = str(uuid.uuid4())
    with patch.object(SingleUseAdapter, "discovery", return_value={"instance_id": conflicting_id}):
        response = client.get("/api/test-management/discovery/")
    assert response.status_code == 200
    assert response.data["instance_id"] == INSTANCE
    assert response.data["instance_id"] != conflicting_id
