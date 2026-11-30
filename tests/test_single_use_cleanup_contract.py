"""Core lifecycle guarantees using synthetic persistence, not an app adapter."""
from unittest.mock import patch

import psycopg
import pytest
from django.contrib.auth import get_user_model
from django.conf import settings
from django.db import connection
from django.test import override_settings
from django.urls import resolve

from django_core_micha.test_management.models import TestAccount, TestMailMessage, TestRun
from tests.test_test_management_single_use import CONFIG, URL, SingleUseAdapter, client, start


ATOMIC_DATABASES = {
    **settings.DATABASES,
    "default": {**settings.DATABASES["default"], "ATOMIC_REQUESTS": True},
}


class AdapterInterruption(BaseException):
    """Represents process interruption without stopping pytest itself."""


def account_for(client, run):
    response = client.post(f"{URL}{run}/accounts/", {
        "idempotency_key": "a", "template": "fake", "synthetic_identity": {},
        "password": "long-password-123",
    }, format="json")
    assert response.status_code == 201
    return TestAccount.objects.get(handle=response.data["handle"])


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF="tests.urls_test_management", INSTALLED_APPS=[*settings.INSTALLED_APPS, "django.contrib.sessions"], **CONFIG)
def test_synthetic_persistent_credentials_and_session_are_revoked_through_adapter(client):
    run = start(client).data["handle"]
    account = account_for(client, run)
    user = get_user_model().objects.create_user(username="synthetic", password="initial-password")
    from django.contrib.sessions.backends.db import SessionStore
    from django.contrib.sessions.models import Session

    with connection.schema_editor() as schema:
        schema.create_model(Session)
    try:
        session = SessionStore()
        session["_auth_user_id"] = str(user.pk)
        session.create()
        session_key = session.session_key
        assert SessionStore(session_key).load()["_auth_user_id"] == str(user.pk)
        assert user.check_password("initial-password")

        def revoke(self, *, run):
            user.set_unusable_password()
            get_user_model().objects.filter(pk=user.pk).update(password=user.password)
            assert not get_user_model().objects.get(pk=user.pk).has_usable_password()
            Session.objects.filter(session_key=session_key).delete()
            return {"revoked": True}

        with patch("django_core_micha.test_management.services.adapter", return_value=SingleUseAdapter()), patch.object(SingleUseAdapter, "revoke_single_use_run", revoke):
            assert client.post(f"{URL}{run}/close/", {}, format="json").data["status"] == "pending_disposal"
        user.refresh_from_db()
        account.refresh_from_db()
        assert not user.has_usable_password()
        assert not user.check_password("initial-password")
        assert not Session.objects.filter(session_key=session_key).exists()
        assert SessionStore(session_key).load() == {}
        assert account.status == TestAccount.Status.REVOKED
    finally:
        with connection.schema_editor() as schema:
            schema.delete_model(Session)


@pytest.mark.parametrize("result", ["exception", "non-dict", "extra-key", "false"])
@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF="tests.urls_test_management", **CONFIG)
def test_invalid_adapter_result_rolls_back_mutation_but_keeps_cleanup_intent(client, result):
    handle = start(client).data["handle"]
    account = account_for(client, handle)
    message = TestMailMessage.objects.create(run=account.run, account=account, link="https://example.invalid/recover/secret")

    def revoke(self, *, run):
        persisted = TestRun.objects.get(pk=run.pk)
        assert (persisted.status, persisted.recovery_reason) == ("recoverable", "cleanup")
        message.refresh_from_db()
        assert (message.status, message.link) == ("discarded", "")
        TestAccount.objects.filter(pk=account.pk).update(user_ref="changed")
        if result == "exception":
            raise ValueError("synthetic adapter failure")
        return {"non-dict": True, "extra-key": {"revoked": True, "extra": True},
                "false": {"revoked": False}}[result]

    with patch.object(SingleUseAdapter, "revoke_single_use_run", revoke):
        assert client.post(f"{URL}{handle}/close/", {}, format="json").status_code == 500
    account.refresh_from_db()
    message.refresh_from_db()
    run = TestRun.objects.get(handle=handle)
    assert account.user_ref == "fake-user" and account.status == "active"
    assert (run.status, run.recovery_reason) == ("recoverable", "cleanup")
    assert (message.status, message.link) == ("discarded", "")
    assert start(client, idempotency_key="other").status_code == 409
    assert client.post(f"{URL}{handle}/recover/", {}, format="json").status_code == 409


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF="tests.urls_test_management", **CONFIG)
def test_interrupted_adapter_leaves_cleanup_intent_and_prevents_reuse(client):
    handle = start(client).data["handle"]
    account = account_for(client, handle)
    message = TestMailMessage.objects.create(run=account.run, account=account, link="https://example.invalid/recovery")

    def interrupt(self, *, run):
        TestAccount.objects.filter(pk=account.pk).update(user_ref="uncommitted")
        raise KeyboardInterrupt()

    with patch.object(SingleUseAdapter, "revoke_single_use_run", interrupt):
        with pytest.raises(KeyboardInterrupt):
            client.post(f"{URL}{handle}/close/", {}, format="json")
    account.refresh_from_db()
    message.refresh_from_db()
    run = TestRun.objects.get(handle=handle)
    assert account.user_ref == "fake-user"
    assert (run.status, run.recovery_reason) == ("recoverable", "cleanup")
    assert (message.status, message.link) == ("discarded", "")
    assert start(client, idempotency_key="other").status_code == 409


@pytest.mark.django_db(transaction=True)
@override_settings(ROOT_URLCONF="tests.urls_test_management", DATABASES=ATOMIC_DATABASES, **CONFIG)
def test_atomic_close_route_commits_cleanup_intent_before_interrupted_revocation(client):
    handle = start(client).data["handle"]
    account = account_for(client, handle)
    message = TestMailMessage.objects.create(
        run=account.run, account=account, link="https://example.invalid/recovery",
    )
    close_callback = resolve(f"{URL}{handle}/close/").func
    assert "default" in close_callback._non_atomic_requests
    adapter_called = []

    def interrupt(self, *, run):
        adapter_called.append(True)
        db = connection.settings_dict
        with psycopg.connect(
            host=db["HOST"], port=db["PORT"], dbname=db["NAME"],
            user=db["USER"], password=db["PASSWORD"], autocommit=True,
        ) as observer:
            with observer.cursor() as cursor:
                table = connection.ops.quote_name(TestRun._meta.db_table)
                cursor.execute(
                    f"SELECT status, recovery_reason FROM {table} WHERE id = %s",
                    [str(run.pk)],
                )
                assert cursor.fetchone() == ("recoverable", "cleanup")
        TestAccount.objects.filter(pk=account.pk).update(user_ref="uncommitted")
        raise AdapterInterruption()

    with patch.object(SingleUseAdapter, "revoke_single_use_run", interrupt):
        with pytest.raises(AdapterInterruption):
            client.post(f"{URL}{handle}/close/", {}, format="json")
    assert adapter_called == [True]
    account.refresh_from_db()
    message.refresh_from_db()
    run = TestRun.objects.get(handle=handle)
    assert account.user_ref == "fake-user"
    assert (run.status, run.recovery_reason) == ("recoverable", "cleanup")
    assert (message.status, message.link) == ("discarded", "")
    assert start(client, idempotency_key="other").status_code == 409
