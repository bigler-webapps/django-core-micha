"""Confirming the deletion at that moment: the password, a new sign-in with the connected
account, a passkey. Provider answers are built with the library's own objects."""
import json
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from allauth.account.models import EmailAddress
from allauth.mfa import app_settings as mfa_settings
from allauth.mfa.models import Authenticator
from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, generate_totp_secret, hotp_value
from allauth.socialaccount.models import SocialAccount
from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter
from allauth.socialaccount.providers.microsoft.views import MicrosoftGraphOAuth2Adapter
from allauth.socialaccount.providers.oauth2.client import OAuth2Client
from django.contrib.auth import get_user_model
from django.test import Client

from django_core_micha.auth import account_deletion_confirmation as confirmation
from tests.test_account_self_deletion import Policy, mailed_code

pytestmark = pytest.mark.django_db

User = get_user_model()
BASE = "/api/auth/browser/v1"
INFO = "/api/users/current/account-deletion/"
PREPARE = INFO + "prepare/"
REDIRECT = f"{BASE}/auth/provider/redirect"
PASSKEY = f"{BASE}/auth/webauthn/reauthenticate"
TWO_FACTOR = f"{BASE}/auth/2fa/reauthenticate"
LIBRARY_PASSWORD = f"{BASE}/auth/reauthenticate"
RETURN = "/social-return"
PASSWORD = "Existing-Password-927!"
CONFIRM = "Auth.ACCOUNT_DELETION_CONFIRMATION_REQUIRED"


@pytest.fixture(autouse=True)
def app(social_api, monkeypatch):
    social_api.ACCOUNT_DELETION_ENABLED = True
    social_api.ACCOUNT_DELETION_POLICY = "tests.test_account_self_deletion.Policy"
    social_api.ENV_TYPE = "production"
    social_api.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    for name, value in {"script": None, "broken": False, "impersonating": False, "own_data_error": None, "own_data_calls": []}.items():
        monkeypatch.setattr(Policy, name, value)


@pytest.fixture
def browser():
    return Client(enforce_csrf_checks=True)


def send(browser, method, url, data=None, csrf=True):
    token = browser.cookies.get("csrftoken")
    extra = {"HTTP_X_CSRFTOKEN": token.value} if token and csrf else {}
    return getattr(browser, method)(url, json.dumps(data or {}), content_type="application/json", **extra)


def sign_in(browser, user):
    browser.force_login(user)
    browser.get("/api/csrf/")


def with_password(email="ada@example.test"):
    user = User.objects.create_user(username=email, email=email, password=PASSWORD)
    EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
    return user


def without_password(email="ada@example.test", provider="google", uid="google-1"):
    """An account opened with a provider: no password, a connected account."""
    user = User.objects.create_user(username=email, email=email, password=None)
    EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
    if provider:
        SocialAccount.objects.create(user=user, provider=provider, uid=uid, extra_data={})
    return user


@pytest.fixture
def provider(monkeypatch):
    """Sign in with a provider through the redirect and the callback of the API."""
    answers = {}
    monkeypatch.setattr(OAuth2Client, "get_access_token", lambda self, code, pkce_code_verifier=None: {"access_token": "token"})
    monkeypatch.setattr(GoogleOAuth2Adapter, "_fetch_user_info", lambda self, token: answers["google"])
    monkeypatch.setattr(
        MicrosoftGraphOAuth2Adapter, "complete_login",
        lambda self, request, app, token, **kwargs: self.get_provider().sociallogin_from_response(request, answers["microsoft"]),
    )

    def go(browser, which, uid, email="ada@example.test"):
        answers["google"] = {"id": uid, "email": email, "verified_email": True, "given_name": "Ada", "family_name": "L"}
        answers["microsoft"] = {"id": uid, "mail": email, "givenName": "Max", "surname": "Muster"}
        browser.get("/api/csrf/")
        token = browser.cookies["csrftoken"].value
        started = browser.post(REDIRECT, {"provider": which, "callback_url": RETURN, "process": "login"}, HTTP_X_CSRFTOKEN=token)
        assert started.status_code == 302, started.content
        state = parse_qs(urlparse(started["Location"]).query)["state"][0]
        done = browser.get(f"/api/accounts/{which}/login/callback/", {"code": "code", "state": state})
        assert done.status_code == 302 and urlparse(done["Location"]).path == RETURN and not urlparse(done["Location"]).query
        return done

    return go


def deleted(user):
    return not User.objects.filter(pk=user.pk).exists()


def with_passkey(monkeypatch):
    """An account without a password that has a passkey, and a passkey answer that the
    library accepts."""
    ada = without_password(provider=None)
    key = Authenticator.objects.create(user=ada, type=Authenticator.Type.WEBAUTHN, data={"name": "key"})
    monkeypatch.setattr(
        "allauth.mfa.webauthn.internal.auth.parse_authentication_response",
        lambda credential: SimpleNamespace(response=SimpleNamespace(authenticator_data=SimpleNamespace(is_user_verified=lambda: True))),
    )
    monkeypatch.setattr("allauth.mfa.webauthn.internal.auth.complete_authentication", lambda user, credential: key)
    return ada


def test_the_right_password_deletes(browser):
    ada = with_password()
    sign_in(browser, ada)

    response = send(browser, "post", INFO, {"password": PASSWORD, "code": mailed_code(browser)})

    assert response.status_code == 200 and deleted(ada)


@pytest.mark.parametrize("body, code", [
    ({"password": "Wrong-Password-927!"}, "Auth.ACCOUNT_DELETION_PASSWORD_INVALID"),
    ({}, "Auth.ACCOUNT_DELETION_PASSWORD_REQUIRED"),
    ({"password": ""}, "Auth.ACCOUNT_DELETION_PASSWORD_REQUIRED"),
    ({"password": ["a"]}, "Auth.ACCOUNT_DELETION_PASSWORD_REQUIRED"),
])
def test_a_wrong_or_missing_password_deletes_nothing(browser, body, code):
    ada = with_password()
    sign_in(browser, ada)

    response = send(browser, "post", INFO, body)

    assert (response.status_code, response.json()) == (400, {"code": code})
    assert not deleted(ada) and not Policy.own_data_calls


def test_too_many_passwords_are_refused_and_count_with_the_library_s_confirming_again(browser, settings):
    settings.ACCOUNT_RATE_LIMITS = {"reauthenticate": "3/m/user"}
    ada = with_password()
    sign_in(browser, ada)
    for _ in range(2):  # the library's own way of confirming again shares the budget
        assert send(browser, "post", LIBRARY_PASSWORD, {"password": "Wrong-Password-927!"}).status_code == 400

    assert send(browser, "post", INFO, {"password": "Wrong-Password-927!"}).status_code == 400
    limited = send(browser, "post", INFO, {"password": PASSWORD})  # the right one, too late

    assert (limited.status_code, limited.json()) == (429, {"code": "Auth.ACCOUNT_DELETION_RATE_LIMITED"})
    assert not deleted(ada)


def test_a_sign_in_confirmation_does_not_replace_the_password_of_an_account_that_has_one(browser):
    ada = with_password()
    sign_in(browser, ada)
    session = browser.session
    session[confirmation.GRANT_KEY] = {"user": str(ada.pk), "at": time.time()}
    session.save()

    assert send(browser, "post", PREPARE).json() == {"code": "Auth.ACCOUNT_DELETION_CONFIRM_WITH_PASSWORD"}
    assert send(browser, "post", INFO).json() == {"code": "Auth.ACCOUNT_DELETION_PASSWORD_REQUIRED"}
    assert not deleted(ada)


def test_a_recent_ordinary_sign_in_is_not_a_confirmation(browser, provider):
    ada = without_password()
    sign_in(browser, ada)
    provider(browser, "google", "google-1")  # signed in just now, but for another purpose

    response = send(browser, "post", INFO)

    assert (response.status_code, response.json()) == (403, {"code": CONFIRM})
    assert not deleted(ada)


@pytest.mark.parametrize("which, uid", [("google", "google-1"), ("microsoft", "microsoft-1")])
def test_a_new_sign_in_with_the_connected_account_confirms(browser, provider, which, uid):
    ada = without_password(provider=which, uid=uid)
    sign_in(browser, ada)
    asked = send(browser, "post", PREPARE)
    assert asked.status_code == 200 and asked.json()["providers"] == [which] and asked.json()["expires_in"] == 300
    provider(browser, which, uid)  # a new sign-in ends an earlier code: ask for it afterwards

    response = send(browser, "post", INFO, {"code": mailed_code(browser)})

    assert response.status_code == 200 and deleted(ada)


def test_a_sign_in_at_another_account_does_not_confirm_and_deletes_nobody(browser, provider):
    ada = without_password()
    other = without_password("bea@example.test", uid="google-2")
    sign_in(browser, ada)
    send(browser, "post", PREPARE)
    provider(browser, "google", "google-2", email="bea@example.test")  # a sign-in at somebody else's account

    response = send(browser, "post", INFO)

    assert (response.status_code, response.json()) == (403, {"code": CONFIRM})
    assert not deleted(ada) and not deleted(other)


def test_a_grant_written_for_another_account_is_refused(browser):
    ada = without_password()
    other = without_password("bea@example.test", uid="google-2")
    sign_in(browser, ada)
    session = browser.session
    session[confirmation.GRANT_KEY] = {"user": str(other.pk), "at": time.time()}
    session.save()

    assert send(browser, "post", INFO).json() == {"code": CONFIRM}
    assert not deleted(ada) and not deleted(other)


def test_a_passkey_confirms_together_with_the_code_by_mail(browser, monkeypatch):
    ada = with_passkey(monkeypatch)
    sign_in(browser, ada)

    asked = send(browser, "post", PREPARE)
    assert asked.json()["passkey"] is True and asked.json()["providers"] == []
    assert send(browser, "post", INFO).json() == {"code": CONFIRM}  # nothing confirmed yet
    assert send(browser, "post", PASSKEY, {"credential": {"id": "x"}}).status_code == 200
    alone = send(browser, "post", INFO)
    assert (alone.status_code, alone.json()) == (400, {"code": "Auth.ACCOUNT_DELETION_CODE_REQUIRED"})

    response = send(browser, "post", INFO, {"code": mailed_code(browser)})

    assert response.status_code == 200 and deleted(ada)


def test_a_totp_or_a_recovery_code_does_not_confirm(browser, monkeypatch):
    ada = with_passkey(monkeypatch)
    secret = generate_totp_secret()
    TOTP.activate(ada, secret)
    recovery = RecoveryCodes.activate(ada)
    sign_in(browser, ada)
    assert send(browser, "post", PREPARE).status_code == 200

    totp = format_hotp_value(hotp_value(secret, int(time.time()) // mfa_settings.TOTP_PERIOD))
    for value in (totp, recovery.get_unused_codes()[0]):
        confirmed_again = send(browser, "post", TWO_FACTOR, {"code": value})
        assert confirmed_again.status_code == 200, confirmed_again.content  # the library accepts it
        assert send(browser, "post", INFO).json() == {"code": CONFIRM}

    assert not deleted(ada)


def test_a_connection_made_by_the_confirming_sign_in_does_not_confirm(browser, provider):
    ada = without_password(provider="microsoft", uid="microsoft-1")
    sign_in(browser, ada)
    assert send(browser, "post", PREPARE).status_code == 200
    provider(browser, "google", "google-new")  # the same address: connected by the library on the way
    assert SocialAccount.objects.filter(user=ada, provider="google", uid="google-new").exists()

    response = send(browser, "post", INFO)

    assert (response.status_code, response.json()) == (403, {"code": CONFIRM})
    assert not deleted(ada)


def test_a_passkey_confirmation_without_the_request_for_it_is_no_confirmation(browser, monkeypatch):
    ada = with_passkey(monkeypatch)
    sign_in(browser, ada)
    assert send(browser, "post", PASSKEY, {"credential": {"id": "x"}}).status_code == 200  # the library's own use

    assert send(browser, "post", INFO).json() == {"code": CONFIRM}
    assert not deleted(ada)


@pytest.mark.parametrize("late", ["signin", "delete"])
def test_a_confirmation_older_than_five_minutes_is_refused(browser, provider, monkeypatch, late):
    ada = without_password()
    sign_in(browser, ada)
    send(browser, "post", PREPARE)
    later = SimpleNamespace(time=lambda: time.time() + 301)
    if late == "signin":
        monkeypatch.setattr(confirmation, "time", later)
        provider(browser, "google", "google-1")
    else:
        provider(browser, "google", "google-1")
        monkeypatch.setattr(confirmation, "time", later)

    response = send(browser, "post", INFO)

    assert (response.status_code, response.json()) == (403, {"code": CONFIRM})
    assert not deleted(ada)


def test_a_blocked_attempt_leaves_the_confirmation_for_the_next_one(browser, provider):
    ada = without_password()
    sign_in(browser, ada)
    send(browser, "post", PREPARE)
    provider(browser, "google", "google-1")
    code = mailed_code(browser)
    Policy.own_data_error = ValueError("the app's work failed")

    blocked = send(browser, "post", INFO, {"code": code})
    Policy.own_data_error = None
    assert confirmation.GRANT_KEY in browser.session
    done = send(browser, "post", INFO, {"code": code})

    assert (blocked.status_code, blocked.json()["code"]) == (409, "Auth.ACCOUNT_DELETION_BLOCKED")
    assert done.status_code == 200 and deleted(ada)


def test_a_confirmation_of_one_session_does_not_serve_another(browser, provider):
    ada = without_password()
    sign_in(browser, ada)
    send(browser, "post", PREPARE)
    provider(browser, "google", "google-1")
    other_session = Client(enforce_csrf_checks=True)
    sign_in(other_session, ada)

    response = send(other_session, "post", INFO)

    assert (response.status_code, response.json()) == (403, {"code": CONFIRM})
    assert not deleted(ada)


def test_nothing_to_confirm_with_gives_a_clear_answer(browser):
    ada = without_password(provider=None)
    sign_in(browser, ada)

    response = send(browser, "post", PREPARE)

    assert (response.status_code, response.json()) == (409, {"code": "Auth.ACCOUNT_DELETION_NO_CONFIRMATION_METHOD"})
    assert browser.get(INFO).json()["confirmation"] == {"method": "reauthentication", "providers": [], "passkey": False, "window_seconds": 300}


def test_a_page_of_another_site_cannot_ask_or_delete(browser):
    ada = with_password()
    sign_in(browser, ada)

    for url, body in ((INFO, {"password": PASSWORD}), (PREPARE, {})):
        response = send(browser, "post", url, body, csrf=False)
        assert response.status_code == 403
    assert not deleted(ada) and not Policy.own_data_calls
