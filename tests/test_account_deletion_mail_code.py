"""The code by mail that every deletion needs, and the seven days after a new address."""
import json
import logging
import re
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from django_core_micha.auditlog.models import AuditEvent
from django_core_micha.auth import account_deletion
from django_core_micha.auth import account_deletion_history as history
from django_core_micha.auth import account_deletion_mail_code as mail_code
from tests.test_account_deletion_confirmation import sign_in, with_password
from tests.test_account_self_deletion import Policy, mailed_code

pytestmark = pytest.mark.django_db

User = get_user_model()
BASE = "/api/auth/browser/v1"
ADDRESSES = f"{BASE}/account/email"
INFO = "/api/users/current/account-deletion/"
CODE = INFO + "code/"
PASSWORD = "Existing-Password-927!"
REQUIRED = "Auth.ACCOUNT_DELETION_CODE_REQUIRED"
INVALID = "Auth.ACCOUNT_DELETION_CODE_INVALID"
TOO_MANY = "Auth.ACCOUNT_DELETION_CODE_TOO_MANY_TRIES"
TRIES_KEY = "dcm:account-deletion-code-tries:{}"


@pytest.fixture(autouse=True)
def app(social_api, monkeypatch):
    social_api.ACCOUNT_DELETION_ENABLED = True
    social_api.ACCOUNT_DELETION_POLICY = "tests.test_account_self_deletion.Policy"
    social_api.ENV_TYPE = "production"
    social_api.PROJECT_NAME = "Example App"
    social_api.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    social_api.LANGUAGE_CODE = "en"
    mail.outbox = []
    for name, value in {"script": None, "broken": False, "impersonating": False, "own_data_error": None, "own_data_calls": []}.items():
        monkeypatch.setattr(Policy, name, value)


@pytest.fixture
def browser():
    return Client(enforce_csrf_checks=True)


def send(browser, method, url, data=None, csrf=True):
    token = browser.cookies.get("csrftoken")
    extra = {"HTTP_X_CSRFTOKEN": token.value} if token and csrf else {}
    return getattr(browser, method)(url, json.dumps(data or {}), content_type="application/json", **extra)


def deleted(user):
    return not User.objects.filter(pk=user.pk).exists()


def delete(browser, code=None, password=PASSWORD):
    body = {"password": password}
    if code is not None:
        body["code"] = code
    return send(browser, "post", INFO, body)


def other_code(code):
    return f"{(int(code) + 1) % 10 ** 6:06d}"


def five_wrong_tries(browser, code):
    for _ in range(mail_code.MAX_TRIES):
        wrong = delete(browser, code=other_code(code))
        assert (wrong.status_code, wrong.json()) == (400, {"code": INVALID})


def test_every_deletion_needs_the_code_and_the_answer_names_no_requirement(browser):
    ada = with_password()
    sign_in(browser, ada)

    assert "mail_code" not in browser.get(INFO).json()
    for code in (None, "", "   ", 123456):
        alone = delete(browser, code=code)
        assert (alone.status_code, alone.json()) == (400, {"code": REQUIRED})
    assert not deleted(ada) and not Policy.own_data_calls

    assert delete(browser, code=mailed_code(browser)).status_code == 200 and deleted(ada)


@pytest.mark.parametrize("language, words", [("en", "Your code"), ("de", "Dein Code"), ("fr", "Ton code")])
def test_the_code_goes_to_the_address_without_name_or_link(browser, settings, language, words):
    settings.LANGUAGE_CODE = language
    ada = with_password()
    User.objects.filter(pk=ada.pk).update(first_name="Ada", last_name="Lovelace")
    sign_in(browser, ada)

    response = send(browser, "post", CODE)

    assert response.json() == {"code": "Auth.ACCOUNT_DELETION_CODE_SENT", "expires_in": 600}
    [message] = mail.outbox
    html, mimetype = message.alternatives[0]
    code = re.search(r"\b\d{6}\b", message.body).group()
    assert message.to == ["ada@example.test"] and mimetype == "text/html" and code in html
    assert words in message.subject and "Example App" in message.subject
    for text in (message.subject, message.body, html):
        assert "Ada" not in text and "Lovelace" not in text
    assert "http" not in message.body and "<a " not in html
    stored = browser.session[mail_code.SESSION_KEY]
    assert stored["user"] == str(ada.pk) and code not in json.dumps(stored)


def test_a_wrong_code_five_times_ends_that_code(browser):
    ada = with_password()
    sign_in(browser, ada)
    code = mailed_code(browser)

    five_wrong_tries(browser, code)
    late = delete(browser, code=code)

    assert (late.status_code, late.json()) == (429, {"code": TOO_MANY})
    assert not deleted(ada)
    assert delete(browser, code=mailed_code(browser)).status_code == 200  # a new code, new tries


def test_the_tries_counted_in_the_session_stop_a_code_on_their_own(browser):
    ada = with_password()
    sign_in(browser, ada)
    code = mailed_code(browser)
    five_wrong_tries(browser, code)
    counted = TRIES_KEY.format(browser.session[mail_code.SESSION_KEY]["digest"])
    assert cache.get(counted) == mail_code.MAX_TRIES  # the key the module counts under
    cache.delete(counted)  # only the session counts now

    late = delete(browser, code=code)

    assert (late.status_code, late.json()) == (429, {"code": TOO_MANY})
    assert not deleted(ada)


def test_the_tries_counted_in_the_cache_stop_a_code_on_their_own(browser):
    ada = with_password()
    sign_in(browser, ada)
    code = mailed_code(browser)
    five_wrong_tries(browser, code)
    session = browser.session
    session[mail_code.SESSION_KEY] = {**session[mail_code.SESSION_KEY], "tries": 0}  # only the cache counts now
    session.save()

    late = delete(browser, code=code)

    assert (late.status_code, late.json()) == (429, {"code": TOO_MANY})
    assert not deleted(ada)


def test_a_code_is_valid_for_ten_minutes(browser, monkeypatch):
    ada = with_password()
    sign_in(browser, ada)
    code = mailed_code(browser)
    monkeypatch.setattr(mail_code, "time", SimpleNamespace(time=lambda: time.time() + 601))

    response = delete(browser, code=code)

    assert (response.status_code, response.json()) == (400, {"code": "Auth.ACCOUNT_DELETION_CODE_EXPIRED"})
    assert not deleted(ada)


def test_a_code_serves_only_the_session_and_account_it_was_sent_for(browser):
    ada = with_password()
    bea = with_password("bea@example.test")
    sign_in(browser, ada)
    code = mailed_code(browser)
    other_session = Client(enforce_csrf_checks=True)
    sign_in(other_session, ada)

    assert delete(other_session, code=code).json() == {"code": INVALID}
    session = other_session.session
    session[mail_code.SESSION_KEY] = {**browser.session[mail_code.SESSION_KEY], "user": str(bea.pk)}
    session.save()
    assert delete(other_session, code=code).json() == {"code": INVALID}
    assert not deleted(ada) and not deleted(bea)


def test_a_blocked_attempt_does_not_spend_the_code(browser):
    ada = with_password()
    sign_in(browser, ada)
    code = mailed_code(browser)
    Policy.own_data_error = ValueError("failed")

    refused = delete(browser, code=code)
    assert (refused.status_code, refused.json()) == (409, {"code": "Auth.ACCOUNT_DELETION_BLOCKED"})
    assert not deleted(ada)
    Policy.own_data_error = None

    assert delete(browser, code=code).status_code == 200 and deleted(ada)


def test_a_right_code_whose_deletion_is_blocked_is_given_its_try_back(browser):
    ada = with_password()
    sign_in(browser, ada)
    code = mailed_code(browser)
    Policy.own_data_error = ValueError("failed")

    for _ in range(mail_code.MAX_TRIES + 1):  # more often than a wrong code may be tried
        blocked = delete(browser, code=code)
        assert (blocked.status_code, blocked.json()) == (409, {"code": "Auth.ACCOUNT_DELETION_BLOCKED"})
    Policy.own_data_error = None

    response = delete(browser, code=code)

    assert response.status_code == 200 and deleted(ada)


def test_sending_codes_is_limited_per_account(browser):
    ada = with_password()
    sign_in(browser, ada)
    for _ in range(mail_code.SEND_LIMIT):
        assert send(browser, "post", CODE).status_code == 200

    limited = send(browser, "post", CODE)

    assert (limited.status_code, limited.json()) == (429, {"code": "Auth.ACCOUNT_DELETION_CODE_RATE_LIMITED"})
    assert len(mail.outbox) == mail_code.SEND_LIMIT


def test_the_send_limit_counts_the_account_not_the_session(browser):
    ada = with_password()
    sign_in(browser, ada)
    second_client = Client(enforce_csrf_checks=True)
    sign_in(second_client, ada)
    for _ in range(mail_code.SEND_LIMIT):
        assert send(browser, "post", CODE).status_code == 200

    limited = send(second_client, "post", CODE)

    assert (limited.status_code, limited.json()) == (429, {"code": "Auth.ACCOUNT_DELETION_CODE_RATE_LIMITED"})
    assert len(mail.outbox) == mail_code.SEND_LIMIT


def test_a_code_mail_that_cannot_be_sent_is_said_and_nothing_is_deleted(browser, settings, caplog):
    settings.EMAIL_BACKEND = "tests.test_account_self_deletion.FailingBackend"
    ada = with_password()
    sign_in(browser, ada)
    caplog.set_level(logging.WARNING)

    response = send(browser, "post", CODE)

    assert (response.status_code, response.json()) == (503, {"code": "Auth.ACCOUNT_DELETION_CODE_NOT_SENT"})
    assert mail_code.SESSION_KEY not in browser.session and not deleted(ada)
    assert "ada@example.test" not in caplog.text and "smtp" not in caplog.text


def test_an_account_without_an_address_cannot_get_a_code_and_so_cannot_delete(browser):
    ada = with_password()
    User.objects.filter(pk=ada.pk).update(email="")
    sign_in(browser, ada)

    response = send(browser, "post", CODE)

    assert (response.status_code, response.json()) == (503, {"code": "Auth.ACCOUNT_DELETION_CODE_NOT_SENT"})
    assert delete(browser).json() == {"code": REQUIRED}
    assert not deleted(ada) and not mail.outbox


def test_the_code_route_has_the_refusals_of_the_others(browser, settings):
    ada = with_password()
    sign_in(browser, ada)

    assert send(browser, "post", CODE, csrf=False).status_code == 403
    assert Client().post(CODE).status_code == 403
    Policy.impersonating = True
    assert send(browser, "post", CODE).json()["code"] == "Auth.ACCOUNT_DELETION_NOT_ALLOWED"
    settings.ACCOUNT_DELETION_ENABLED = False
    assert send(browser, "post", CODE).json() == {"code": "Auth.ACCOUNT_DELETION_NOT_OFFERED"}
    assert not mail.outbox


def test_a_new_address_blocks_deleting_for_seven_days(browser):
    ada = with_password()
    sign_in(browser, ada)
    assert browser.get(INFO).json()["available_from"] is None  # the address it was opened with does not count
    added = send(browser, "post", ADDRESSES, {"email": "intruder@example.test"})
    assert added.status_code == 200, added.content
    event = AuditEvent.objects.get(actor=ada, event_type=history.ADDRESS_ADDED_EVENT)
    until = event.created_at + timedelta(days=7)
    code = mailed_code(browser)

    info = browser.get(INFO).json()
    refused = delete(browser, code=code)

    assert info["can_delete"] is False and parse_datetime(info["available_from"]) == until
    assert refused.status_code == 409
    assert refused.json() == {"code": "Auth.ACCOUNT_DELETION_NEW_ADDRESS", "available_from": info["available_from"]}
    assert not deleted(ada) and not Policy.own_data_calls
    with pytest.raises(account_deletion.NewAddressError):  # asked again inside the transaction
        account_deletion.delete_account(User.objects.get(pk=ada.pk))

    AuditEvent.objects.filter(pk=event.pk).update(created_at=timezone.now() - timedelta(days=7, seconds=1))
    assert browser.get(INFO).json()["available_from"] is None
    assert delete(browser, code=code).status_code == 200 and deleted(ada)
