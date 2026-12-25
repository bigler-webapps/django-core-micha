"""A confirmation by signing in again: it waits for the second factor of the account, and a
deletion spends it together with the code."""
import time
from importlib import import_module

import pytest
from allauth.mfa import app_settings as mfa_settings
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, generate_totp_secret, hotp_value
from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from django.test import Client

from django_core_micha.auth import account_deletion_confirmation as confirmation
from django_core_micha.auth import account_deletion_mail_code as mail_code
from tests.test_account_deletion_confirmation import PREPARE, deleted, provider, send, sign_in, without_password
from tests.test_account_self_deletion import INFO, Policy, mailed_code

pytestmark = pytest.mark.django_db

User = get_user_model()
BASE = "/api/auth/browser/v1"
CURRENT = "/api/users/current/"
SECOND_FACTOR = f"{BASE}/auth/2fa/authenticate"

# The provider fixture of the confirmation tests is used here too.
__all__ = ["provider"]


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


@pytest.mark.parametrize("which, uid", [("google", "google-1"), ("microsoft", "microsoft-1")])
def test_a_provider_confirmation_of_an_account_with_a_second_factor_counts_after_the_factor(browser, provider, which, uid):
    ada = without_password(provider=which, uid=uid)
    secret = generate_totp_secret()
    TOTP.activate(ada, secret)
    sign_in(browser, ada)
    assert send(browser, "post", PREPARE).status_code == 200

    provider(browser, which, uid)

    # The sign-in with the provider is only half done: nothing can be asked or deleted yet.
    assert browser.get(CURRENT).status_code in (401, 403)
    assert browser.get(INFO).status_code in (401, 403)
    assert send(browser, "post", INFO, {"code": "000000"}).status_code in (401, 403)
    assert not deleted(ada) and not Policy.own_data_calls

    factor = format_hotp_value(hotp_value(secret, int(time.time()) // mfa_settings.TOTP_PERIOD))
    finished = send(browser, "post", SECOND_FACTOR, {"code": factor})
    assert finished.status_code == 200, finished.content
    response = send(browser, "post", INFO, {"code": mailed_code(browser)})

    assert response.status_code == 200 and deleted(ada)


def test_a_deletion_spends_the_confirmation_and_the_code_of_its_session(browser, provider):
    ada = without_password()
    sign_in(browser, ada)
    send(browser, "post", PREPARE)
    provider(browser, "google", "google-1")
    code = mailed_code(browser)
    key = browser.session.session_key
    assert confirmation.GRANT_KEY in browser.session and mail_code.SESSION_KEY in browser.session

    response = send(browser, "post", INFO, {"code": code})

    assert response.status_code == 200 and deleted(ada)
    store = import_module(django_settings.SESSION_ENGINE).SessionStore(session_key=key)
    assert not store.exists(key)  # the session that did it is gone, and what it held with it
    assert confirmation.GRANT_KEY not in store and mail_code.SESSION_KEY not in store
