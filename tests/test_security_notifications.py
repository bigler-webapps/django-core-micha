import logging
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from allauth.account.internal.flows import manage_email, password_change
from allauth.account.internal.flows.login import record_authentication
from allauth.account.models import EmailAddress
from allauth.core import context
from allauth.mfa.models import Authenticator
from allauth.mfa.signals import authenticator_removed
from allauth.mfa.totp.internal import flows as totp_flows
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.mail.backends.locmem import EmailBackend
from django.test import RequestFactory, override_settings
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.throttling import ScopedRateThrottle

from django_core_micha.auth.views import PasskeyViewSet
from django_core_micha.invitations.views import PasswordResetConfirmView
from django_core_micha.invitations.tokens import invite_token_generator


pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def notification_settings():
    with override_settings(
    ACCOUNT_ADAPTER="django_core_micha.auth.adapters.CoreAccountAdapter",
    ACCOUNT_EMAIL_NOTIFICATIONS=True,
    ACCOUNT_EMAIL_SUBJECT_PREFIX="[Test] ",
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    ALLOWED_HOSTS=["testserver"],
    TEMPLATES=[{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}],
    ):
        yield


@pytest.fixture
def user():
    user = get_user_model().objects.create_user(
        username="notice-user", email="old@example.com", password="old-password-123"
    )
    EmailAddress.objects.create(user=user, email=user.email, primary=True, verified=True)
    return user


def make_unusable(user):
    # Write the column directly, without a model save.
    get_user_model().objects.filter(pk=user.pk).update(password="!unusable")
    user.refresh_from_db()
    assert not user.has_usable_password()


def request_for(user):
    request = RequestFactory().post("/", REMOTE_ADDR="198.51.100.7")
    request.user = user
    request.session = {}
    return request


def confirm(user, *, invite=False):
    token = (invite_token_generator if invite else default_token_generator).make_token(user)
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    request = APIRequestFactory().post(
        "/reset/", {"new_password": "another-strong-password-731"},
        format="json", REMOTE_ADDR="198.51.100.7",
    )
    with patch.object(ScopedRateThrottle, "THROTTLE_RATES", {"password_reset": "1000/hour"}):
        with context.request_context(request):
            return PasswordResetConfirmView.as_view()(request, uidb64=uid, token=token)


def test_shared_default_and_opt_out(user, monkeypatch):
    monkeypatch.setenv("ENV_TYPE", "local")
    from django_core_micha.settings import settings_base
    assert settings_base.ACCOUNT_EMAIL_NOTIFICATIONS is True
    with override_settings(ACCOUNT_EMAIL_NOTIFICATIONS=False):
        response = confirm(user)
    assert response.status_code == 200
    assert not getattr(mail, "outbox", [])


@pytest.mark.parametrize("has_password", [True, False])
def test_reset_and_invite_password_notifications(user, has_password):
    if not has_password:
        make_unusable(user)
    response = confirm(user, invite=not has_password)
    user.refresh_from_db()
    assert response.status_code == 200
    assert user.check_password("another-strong-password-731")
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["old@example.com"]
    expected = "Your password was reset" if has_password else "A password was set for your account"
    assert expected in mail.outbox[0].subject


def test_invitation_accepted_with_an_empty_password_notifies_password_set(user):
    # An invited account has an empty password, which Django counts as usable.
    get_user_model().objects.filter(pk=user.pk).update(password="")
    user.refresh_from_db()
    response = confirm(user, invite=True)
    assert response.status_code == 200
    assert len(mail.outbox) == 1
    assert "A password was set for your account" in mail.outbox[0].subject


@pytest.mark.parametrize("existing", [True, False])
def test_allauth_password_change_and_set(user, existing):
    if not existing:
        make_unusable(user)
    request = request_for(user)
    with patch.object(password_change, "logout_on_password_change", return_value=False), context.request_context(request):
        password_change.change_password(user, "new-password-456")
        finalize = password_change.finalize_password_change if existing else password_change.finalize_password_set
        finalize(request, user)
    assert user.check_password("new-password-456")
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["old@example.com"]
    expected = "Your password was changed" if existing else "A password was set for your account"
    assert expected in mail.outbox[0].subject


def test_totp_activation_and_deactivation(user, django_capture_on_commit_callbacks):
    request = request_for(user)
    form = SimpleNamespace(secret="JBSWY3DPEHPK3PXP")
    with patch("allauth.mfa.totp.internal.flows.raise_if_reauthentication_required"), context.request_context(request):
        # Newer allauth sends the activation notice from a transaction.on_commit callback.
        with django_capture_on_commit_callbacks(execute=True):
            authenticator, _ = totp_flows.activate_totp(request, form)
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [user.email]
        assert "The authenticator app was switched on" in mail.outbox[0].subject
        mail.outbox.clear()
        totp_flows.deactivate_totp(request, authenticator)
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [user.email]
    assert "The authenticator app was switched off" in mail.outbox[0].subject


def test_changed_email_notifies_previous_address(user):
    request = request_for(user)
    new = EmailAddress.objects.create(user=user, email="new@example.com", verified=True)
    with override_settings(ACCOUNT_REAUTHENTICATION_REQUIRED=False), context.request_context(request):
        assert manage_email.mark_as_primary(request, new)
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["old@example.com"]


def delete_passkey(user, key, *, reauthenticated):
    request = APIRequestFactory().delete("/passkeys/1/", REMOTE_ADDR="198.51.100.7")
    request.session = {}
    force_authenticate(request, user=user)
    if reauthenticated:
        record_authentication(request, user, method="password", reauthenticated=True)
    with context.request_context(request):
        return PasskeyViewSet.as_view({"delete": "destroy"})(request, pk=key.pk)


def test_passkey_removal_sends_notification_and_signal(user):
    key = Authenticator.objects.create(user=user, type=Authenticator.Type.WEBAUTHN, data={})
    removed = []

    def receiver(sender, **kwargs):
        removed.append(kwargs["authenticator"].type)

    authenticator_removed.connect(receiver)
    try:
        response = delete_passkey(user, key, reauthenticated=True)
    finally:
        authenticator_removed.disconnect(receiver)
    assert response.status_code == 204
    assert not Authenticator.objects.filter(pk=key.pk).exists()
    assert removed == [Authenticator.Type.WEBAUTHN]
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [user.email]
    assert "A passkey was removed" in mail.outbox[0].subject


def test_passkey_removal_requires_recent_reauthentication(user):
    key = Authenticator.objects.create(user=user, type=Authenticator.Type.WEBAUTHN, data={})
    response = delete_passkey(user, key, reauthenticated=False)
    assert response.status_code == 401
    assert "reauthenticate" in [flow["id"] for flow in response.data["data"]["flows"]]
    assert Authenticator.objects.filter(pk=key.pk).exists()
    assert not mail.outbox


def test_passkey_removal_cleans_up_recovery_codes_with_last_factor(user):
    key = Authenticator.objects.create(user=user, type=Authenticator.Type.WEBAUTHN, data={})
    other = Authenticator.objects.create(user=user, type=Authenticator.Type.WEBAUTHN, data={})
    codes = Authenticator.objects.create(user=user, type=Authenticator.Type.RECOVERY_CODES, data={})

    assert delete_passkey(user, key, reauthenticated=True).status_code == 204
    assert Authenticator.objects.filter(pk=codes.pk).exists()

    assert delete_passkey(user, other, reauthenticated=True).status_code == 204
    assert not Authenticator.objects.filter(user=user).exists()


def test_delivery_failure_does_not_block_password_change(user, caplog):
    with caplog.at_level(logging.WARNING, logger="django_core_micha.auth.adapters"):
        with patch.object(EmailBackend, "send_messages", side_effect=RuntimeError("old@example.com private mail body")):
            response = confirm(user)
    user.refresh_from_db()
    assert response.status_code == 200
    assert response.data == {"code": "Auth.RESET_PASSWORD_SUCCESS"}
    assert user.check_password("another-strong-password-731")
    assert "account/email/password_reset" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "old@example.com" not in caplog.text
    assert "private mail body" not in caplog.text
