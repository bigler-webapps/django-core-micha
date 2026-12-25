"""A person deletes the own account: the switch, the app's part, open matters, one transaction,
the mail, the audit record and the sessions that may not delete."""
import json
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.cache import SessionStore
from django.core import mail
from django.core.checks.registry import registry
from django.core.mail.backends.base import BaseEmailBackend
from django.db import connection, transaction
from django.db.models import ProtectedError
from django.db.models.signals import pre_delete
from django.test import Client, RequestFactory
from django.utils import timezone

from django_core_micha.auditlog.models import AuditEvent
from django_core_micha.auth import account_deletion, services
from django_core_micha.auth.account_deletion import AccountDeletionPolicy, Description, OpenMatter
from django_core_micha.auth.recovery import RecoveryRequest
from django_core_micha.messaging.crypto import register_messaging_app
from django_core_micha.messaging.models import (Conversation, ConversationParticipant, Message, MessageReaction,
                                                MessageThreadReceipt, MessagingApp, MessagingScope, Poll,
                                                PollOption, PollVote)
from django_core_micha.notifications.models import Notification, NotificationRecipient
from django_core_micha.terms.models import TermsAcceptance
from tests.testapp.models import RegistrationGrantStub

pytestmark = pytest.mark.django_db

User = get_user_model()
CURRENT = "/api/users/current/"
INFO = "/api/users/current/account-deletion/"
PREPARE = INFO + "prepare/"
CODE = INFO + "code/"
PASSWORD = "Existing-Password-927!"
POLICY_PATH = "tests.test_account_self_deletion.Policy"
MATTER = OpenMatter("open_invoices", "Open invoices", "One invoice is open.", "/invoices", "Show invoices")


class Policy(AccountDeletionPolicy):
    """The app's part, steered by the tests through class attributes."""

    script = None  # list of answers, one per call of open_matters (the last one repeats)
    broken = False
    impersonating = False
    own_data_error = None
    own_data_calls = []

    def open_matters(self, *, user, language):
        if type(self).broken:
            raise RuntimeError("the app's check is down")
        script = type(self).script or [[]]
        return list(script.pop(0) if len(script) > 1 else script[0])

    def describe(self, *, user, language):
        return Description(deleted=("Your profile",), kept=("Messages without your name",))

    def is_impersonating(self, *, request):
        return type(self).impersonating

    def delete_own_data(self, *, user):
        type(self).own_data_calls.append((user.pk, User.objects.filter(pk=user.pk).exists()))
        if type(self).own_data_error:
            raise type(self).own_data_error


class IncompletePolicy(AccountDeletionPolicy):
    def describe(self, *, user, language):
        return Description()


class FailingBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        raise OSError("smtp is down for ada@example.test")


@pytest.fixture(autouse=True)
def app(social_api, monkeypatch):
    social_api.ACCOUNT_DELETION_ENABLED = True
    social_api.ACCOUNT_DELETION_POLICY = POLICY_PATH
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


def person(email="ada@example.test", first="Ada", last="Lovelace", password=PASSWORD):
    user = User.objects.create_user(username=email, email=email, password=password, first_name=first, last_name=last)
    EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
    return user


def sign_in(browser, user):
    browser.force_login(user)
    browser.get("/api/csrf/")


def send(browser, method, url, data=None):
    token = browser.cookies.get("csrftoken")
    extra = {"HTTP_X_CSRFTOKEN": token.value} if token else {}
    return getattr(browser, method)(url, json.dumps(data or {}), content_type="application/json", **extra)


def mailed_code(browser):
    """Ask for a code and read it from the mail."""
    before = len(mail.outbox)
    response = send(browser, "post", CODE)
    assert response.status_code == 200, response.content
    assert len(mail.outbox) == before + 1
    return re.search(r"\b\d{6}\b", mail.outbox[-1].body).group()


def delete_account(browser, commit, **body):
    """One request, as it stands: for what is refused before the code is looked at."""
    with commit(execute=True):
        return send(browser, "post", INFO, body)


def delete_with_code(browser, commit, **body):
    """Every deletion needs the code by mail: ask for it, then delete."""
    return delete_account(browser, commit, code=mailed_code(browser), **body)


def test_off_by_default_nothing_is_offered_and_nothing_changes(browser, settings):
    del settings.ACCOUNT_DELETION_ENABLED
    assert account_deletion.is_enabled() is False
    ada = person()
    sign_in(browser, ada)

    assert browser.get(CURRENT).json()["account_deletion_offered"] is False
    for response in (browser.get(INFO), send(browser, "post", INFO, {"password": PASSWORD}), send(browser, "post", PREPARE)):
        assert (response.status_code, response.json()) == (404, {"code": "Auth.ACCOUNT_DELETION_NOT_OFFERED"})
    assert User.objects.filter(pk=ada.pk).exists() and not mail.outbox


def test_the_start_check_reports_a_switch_without_the_apps_part_and_billing(settings, monkeypatch):
    def ids():
        return [error.id for error in account_deletion.configuration_check(None)]

    settings.ACCOUNT_DELETION_ENABLED = False
    assert ids() == []
    settings.ACCOUNT_DELETION_ENABLED = "yes"
    assert ids() == ["dcm_auth.E003"]
    settings.ACCOUNT_DELETION_ENABLED = True
    no_billing = account_deletion.apps.is_installed
    monkeypatch.setattr(account_deletion.apps, "is_installed", lambda name: False if "billing" in name else no_billing(name))
    assert ids() == []
    for bad in (None, "tests.test_account_self_deletion.IncompletePolicy", "tests.test_account_self_deletion.Nope", "tests.test_account_self_deletion.PASSWORD"):
        settings.ACCOUNT_DELETION_POLICY = bad
        assert ids() == ["dcm_auth.E001"], bad
    assert account_deletion.configuration_check in registry.registered_checks  # run at the start
    settings.ACCOUNT_DELETION_POLICY = POLICY_PATH
    monkeypatch.setattr(account_deletion.apps, "is_installed", no_billing)
    assert ids() == []  # the test project has billing installed and is a free app: billing no longer refuses
    monkeypatch.setattr(
        account_deletion.apps, "is_installed",
        lambda name: False if name.endswith((".billing", ".auditlog")) else no_billing(name),
    )
    assert ids() == ["dcm_auth.E004"]  # the new address, and the deletion, are read from and written there


def test_on_it_is_offered_and_says_what_is_open_deleted_and_kept(browser):
    Policy.script = [[MATTER]]
    sign_in(browser, person())

    assert browser.get(CURRENT).json()["account_deletion_offered"] is True
    info = browser.get(INFO).json()
    assert info == {
        "offered": True, "can_delete": False, "available_from": None,
        "open_matters": [{"code": "open_invoices", "title": "Open invoices", "summary": "One invoice is open.", "path": "/invoices", "action_label": "Show invoices"}],
        "deleted": ["Your profile"], "kept": ["Messages without your name"], "confirmation": {"method": "password"},
    }


def test_the_offer_is_only_in_the_person_s_own_data(browser, monkeypatch):
    monkeypatch.setattr("django_core_micha.auth.views.can_view_users_admin", lambda user, request=None: True)
    ada, bob = person(), person("bob@example.test", "Bob", "Builder")
    sign_in(browser, ada)

    assert "account_deletion_offered" in browser.get(CURRENT).json()
    detail = browser.get(f"/api/users/{bob.pk}/")
    assert detail.status_code == 200 and detail.json()["id"] == bob.pk
    assert "account_deletion_offered" not in detail.json()
    listed = browser.get("/api/users/").json()
    rows = listed["results"] if isinstance(listed, dict) else listed
    assert len(rows) == 2 and not any("account_deletion_offered" in row for row in rows)


def test_an_app_that_cannot_say_whether_the_person_is_looked_at_refuses(browser, monkeypatch, django_capture_on_commit_callbacks):
    def fail(self, *, request):
        raise RuntimeError("down")

    monkeypatch.setattr(Policy, "is_impersonating", fail)
    ada = person()
    sign_in(browser, ada)

    for response in (browser.get(INFO), delete_account(browser, django_capture_on_commit_callbacks, password=PASSWORD)):
        assert (response.status_code, response.json()) == (403, {"code": "Auth.ACCOUNT_DELETION_NOT_ALLOWED", "reason": "impersonating"})
    assert User.objects.filter(pk=ada.pk).exists()


def test_a_description_that_fails_is_a_failed_check(browser, monkeypatch):
    def fail(self, *, user, language):
        raise RuntimeError("down")

    monkeypatch.setattr(Policy, "describe", fail)
    sign_in(browser, person())

    response = browser.get(INFO)

    assert (response.status_code, response.json()) == (503, {"code": "Auth.ACCOUNT_DELETION_CHECK_FAILED"})


@pytest.mark.parametrize("path", ["/\t/evil.example", "/\n/evil.example", "/ /evil.example", "/invoices\r", "/a b", "/\x00", "//evil.example", "/\\evil.example"])
def test_a_path_that_a_browser_would_read_otherwise_is_a_failed_check(browser, path):
    Policy.script = [[OpenMatter("x", "T", "S", path, "Go")]]
    sign_in(browser, person())

    response = browser.get(INFO)

    assert (response.status_code, response.json()) == (503, {"code": "Auth.ACCOUNT_DELETION_CHECK_FAILED"})


@pytest.mark.parametrize("matter", [
    OpenMatter("", "T", "S", "/p", "Go"), OpenMatter("x", "", "S", "/p", "Go"), OpenMatter("x", "T", "", "/p", "Go"),
    OpenMatter("x", "T", "S", "", "Go"), OpenMatter("x", "T", "S", "/p", ""), OpenMatter("x", "T", "  ", "/p", "Go"),
])
def test_an_open_matter_with_an_empty_text_is_a_failed_check(browser, matter):
    Policy.script = [[matter]]
    sign_in(browser, person())

    response = browser.get(INFO)

    assert (response.status_code, response.json()) == (503, {"code": "Auth.ACCOUNT_DELETION_CHECK_FAILED"})


def test_something_open_refuses_with_the_same_list_and_deletes_nothing(browser, django_capture_on_commit_callbacks):
    ada = person()
    sign_in(browser, ada)
    Policy.script = [[MATTER]]
    asked = browser.get(INFO).json()["open_matters"]

    refused = delete_account(browser, django_capture_on_commit_callbacks, password=PASSWORD)

    assert (refused.status_code, refused.json()["code"]) == (409, "Auth.ACCOUNT_DELETION_OPEN_MATTERS")
    assert refused.json()["open_matters"] == asked
    assert User.objects.filter(pk=ada.pk).exists() and not Policy.own_data_calls and not mail.outbox
    Policy.script = [[]]
    assert delete_with_code(browser, django_capture_on_commit_callbacks, password=PASSWORD).status_code == 200


def test_something_new_between_asking_and_deleting_is_found_inside_the_transaction(browser, django_capture_on_commit_callbacks):
    ada = person()
    sign_in(browser, ada)
    Policy.script = [[], [MATTER]]  # the first look (before the lock) finds nothing, the second one something

    refused = delete_with_code(browser, django_capture_on_commit_callbacks, password=PASSWORD)

    assert (refused.status_code, refused.json()["code"]) == (409, "Auth.ACCOUNT_DELETION_OPEN_MATTERS")
    assert User.objects.filter(pk=ada.pk).exists() and not Policy.own_data_calls and not AuditEvent.objects.filter(event_type=account_deletion.AUDIT_EVENT_TYPE)


@pytest.mark.parametrize("fault", ["raises", "wrong_answer", "bad_address"])
def test_a_failing_check_of_the_app_deletes_nothing(browser, django_capture_on_commit_callbacks, monkeypatch, fault):
    ada = person()
    sign_in(browser, ada)
    if fault == "raises":
        Policy.broken = True
    elif fault == "wrong_answer":
        monkeypatch.setattr(Policy, "open_matters", lambda self, *, user, language: ["not a matter"])
    else:
        Policy.script = [[OpenMatter("x", "T", "S", "https://elsewhere.example/", "Go")]]

    asked = browser.get(INFO)
    refused = delete_account(browser, django_capture_on_commit_callbacks, password=PASSWORD)

    for response in (asked, refused):
        assert (response.status_code, response.json()) == (503, {"code": "Auth.ACCOUNT_DELETION_CHECK_FAILED"})
    assert User.objects.filter(pk=ada.pk).exists() and not mail.outbox


def test_everything_of_the_person_goes_and_nothing_of_others(browser, django_capture_on_commit_callbacks):
    ada, bob = person(), person("bob@example.test", "Bob", "Builder")
    register_messaging_app("test-app")
    app = MessagingApp.objects.create(app_key="test-app", keyset_id="test")
    scope = MessagingScope.objects.create(app=app, kind="global")
    group = Conversation.objects.create(app=app, scope=scope, kind="group")
    root = Message.objects.create(conversation=group, sender=bob, body="hello")
    poll = Poll.objects.create(message=root, question="Lunch?", created_by=bob)
    option = PollOption.objects.create(poll=poll, text="yes")
    notification = Notification.objects.create(notification_type="t", category="c", content={}, dedup_key="k")
    for user in (ada, bob):
        ConversationParticipant.objects.create(conversation=group, user=user, last_read_at=timezone.now())
        MessageReaction.objects.create(message=root, user=user, emoji="+")
        PollVote.objects.create(option=option, user=user)
        MessageThreadReceipt.objects.create(root=root, user=user, last_read_at=timezone.now())
        NotificationRecipient.objects.create(notification=notification, user=user)
    for user in (ada, bob):
        SocialAccount.objects.create(user=user, provider="google", uid=f"g-{user.pk}", extra_data={})
        Authenticator.objects.create(user=user, type=Authenticator.Type.TOTP, data={"secret": "x"})
        Authenticator.objects.create(user=user, type=Authenticator.Type.WEBAUTHN, data={"name": "key"})
        RegistrationGrantStub.objects.create(user=user)
        AuditEvent.objects.create(actor=user, event_type="users.user.logged_in", metadata={})
    sign_in(browser, ada)

    response = delete_with_code(browser, django_capture_on_commit_callbacks, password=PASSWORD)

    assert (response.status_code, response.json()) == (200, {"code": "Auth.ACCOUNT_DELETED"})
    assert Policy.own_data_calls == [(ada.pk, True)]  # the app's work ran before the account went
    assert not User.objects.filter(pk=ada.pk).exists()
    of_a_person = (
        EmailAddress, SocialAccount, Authenticator, RegistrationGrantStub,
        ConversationParticipant, MessageReaction, PollVote, MessageThreadReceipt, NotificationRecipient,
    )
    for model in of_a_person:
        assert model.objects.filter(user_id=ada.pk).count() == 0, model.__name__
        assert model.objects.filter(user=bob).count() >= 1, model.__name__
    assert Message.objects.filter(pk=root.pk, sender=bob).exists()
    assert User.objects.filter(pk=bob.pk).exists() and AuditEvent.objects.filter(actor=bob).exists()
    assert browser.get(CURRENT).status_code in (401, 403)  # the session that did it is over too


@pytest.mark.parametrize("stop", ["app_work", "protected_link"])
def test_an_error_in_the_middle_leaves_everything(browser, django_capture_on_commit_callbacks, stop):
    ada = person()
    SocialAccount.objects.create(user=ada, provider="google", uid="g-1", extra_data={})
    RegistrationGrantStub.objects.create(user=ada)
    sign_in(browser, ada)

    def protect(sender, instance, **kwargs):
        raise ProtectedError("a link with a rule of its own", [instance])

    code = mailed_code(browser)
    if stop == "app_work":
        Policy.own_data_error = ValueError("files could not be removed")
    else:
        pre_delete.connect(protect, sender=User, weak=False, dispatch_uid="test-protect")
    try:
        response = delete_account(browser, django_capture_on_commit_callbacks, password=PASSWORD, code=code)
    finally:
        pre_delete.disconnect(sender=User, dispatch_uid="test-protect")

    assert (response.status_code, response.json()) == (409, {"code": "Auth.ACCOUNT_DELETION_BLOCKED"})
    assert User.objects.filter(pk=ada.pk).exists()
    assert SocialAccount.objects.filter(user=ada).exists() and RegistrationGrantStub.objects.filter(user=ada).exists()
    assert EmailAddress.objects.filter(user=ada).exists()
    assert not AuditEvent.objects.filter(event_type=account_deletion.AUDIT_EVENT_TYPE).exists()
    assert len(mail.outbox) == 1  # the code only, no mail about a deletion
    assert browser.get(CURRENT).status_code == 200  # still signed in


def test_a_second_device_finds_the_account_gone(browser, django_capture_on_commit_callbacks):
    ada = person()
    sign_in(browser, ada)
    other_device = Client(enforce_csrf_checks=True)
    sign_in(other_device, ada)
    stale = User.objects.get(pk=ada.pk)

    delete_with_code(browser, django_capture_on_commit_callbacks, password=PASSWORD)

    assert other_device.get(CURRENT).status_code in (401, 403)
    with pytest.raises(account_deletion.AlreadyDeletedError):
        account_deletion.delete_account(stale)  # the row lock finds nothing


@pytest.mark.django_db(transaction=True)
def test_of_two_devices_at_the_same_moment_the_second_finds_the_account_gone(monkeypatch):
    ada = person()
    first, second = Client(enforce_csrf_checks=True), Client(enforce_csrf_checks=True)
    sign_in(first, ada)
    sign_in(second, ada)
    codes = {"first": mailed_code(first), "second": mailed_code(second)}  # each device has its own code
    mails_before = len(mail.outbox)
    first_holds_the_row, second_is_signed_in = threading.Event(), threading.Event()
    own_data_calls = []

    def open_matters(self, *, user, language):
        if threading.current_thread().name == "second":
            second_is_signed_in.set()
        return []

    def delete_own_data(self, *, user):
        own_data_calls.append(user.pk)
        first_holds_the_row.set()
        assert second_is_signed_in.wait(timeout=10)

    monkeypatch.setattr(Policy, "open_matters", open_matters)
    monkeypatch.setattr(Policy, "delete_own_data", delete_own_data)

    def delete_from(device, name):
        threading.current_thread().name = name
        try:
            return send(device, "post", INFO, {"password": PASSWORD, "code": codes[name]})
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        one = pool.submit(delete_from, first, "first")
        assert first_holds_the_row.wait(timeout=10)
        two = pool.submit(delete_from, second, "second")
        done, late = one.result(timeout=30), two.result(timeout=30)

    assert (done.status_code, done.json()) == (200, {"code": "Auth.ACCOUNT_DELETED"})
    assert (late.status_code, late.json()) == (409, {"code": "Auth.ACCOUNT_ALREADY_DELETED"})
    assert own_data_calls == [ada.pk] and len(mail.outbox) == mails_before + 1


@pytest.fixture
def stored_sessions(transactional_db, settings):
    """Sessions kept in the database. The test project does not install them, so the app
    and its table are added for the test."""
    settings.INSTALLED_APPS = [*settings.INSTALLED_APPS, "django.contrib.sessions"]
    settings.SESSION_ENGINE = "django.contrib.sessions.backends.db"
    from django.contrib.sessions.models import Session

    with connection.schema_editor() as schema:
        schema.create_model(Session)
    try:
        yield Session
    finally:
        with connection.schema_editor() as schema:
            schema.delete_model(Session)


@pytest.mark.django_db(transaction=True)
def test_stored_sessions_of_the_person_are_ended_and_others_are_not(stored_sessions):
    ada, bob = person(), person("bob@example.test", "Bob", "Builder")
    this_device, other_device, bobs_device = (Client(enforce_csrf_checks=True) for _ in range(3))
    sign_in(this_device, ada)
    sign_in(other_device, ada)
    sign_in(bobs_device, bob)

    def signed_in():
        return sorted(row.get_decoded().get("_auth_user_id") for row in stored_sessions.objects.all())

    assert signed_in() == sorted([str(ada.pk), str(ada.pk), str(bob.pk)])

    response = send(this_device, "post", INFO, {"password": PASSWORD, "code": mailed_code(this_device)})

    assert response.status_code == 200
    assert signed_in() == [str(bob.pk)]
    assert other_device.get(CURRENT).status_code in (401, 403)
    assert bobs_device.get(CURRENT).status_code == 200


@pytest.mark.django_db(transaction=True)
def test_a_failing_callback_of_the_app_does_not_claim_that_nothing_was_deleted(browser, stored_sessions, monkeypatch, caplog):
    def delete_own_data(self, *, user):
        def fail():
            raise OSError("the files of ada@example.test could not be removed")

        transaction.on_commit(fail)

    monkeypatch.setattr(Policy, "delete_own_data", delete_own_data)
    ada = person()
    sign_in(browser, ada)
    sign_in(Client(enforce_csrf_checks=True), ada)
    code = mailed_code(browser)
    caplog.set_level(logging.WARNING)

    response = send(browser, "post", INFO, {"password": PASSWORD, "code": code})

    assert (response.status_code, response.json()) == (200, {"code": "Auth.ACCOUNT_DELETED"})
    assert not User.objects.filter(pk=ada.pk).exists()
    assert len(mail.outbox) == 2 and not stored_sessions.objects.exists()  # the code and the confirmation
    assert "OSError" in caplog.text and "ada@example.test" not in caplog.text
    assert "in fail" in caplog.text and "could not be removed" not in caplog.text  # the place, never the message


@pytest.mark.django_db(transaction=True)
def test_an_account_with_accepted_terms_is_deleted_and_leaves_no_record_of_its_values(browser, settings):
    middleware = list(settings.MIDDLEWARE)
    after_authentication = middleware.index("django.contrib.auth.middleware.AuthenticationMiddleware") + 1
    middleware.insert(after_authentication, "django_core_micha.auditlog.middleware.AuditlogActorMiddleware")
    settings.MIDDLEWARE = middleware
    ada = person()
    TermsAcceptance.objects.create(user=ada, app="example", version="1", document_url="https://example.test/terms")
    sign_in(browser, ada)
    code = mailed_code(browser)
    before = list(AuditEvent.objects.values_list("pk", flat=True))

    response = send(browser, "post", INFO, {"password": PASSWORD, "code": code})

    assert (response.status_code, response.json()) == (200, {"code": "Auth.ACCOUNT_DELETED"})
    assert not User.objects.filter(pk=ada.pk).exists() and not TermsAcceptance.objects.exists()
    added = AuditEvent.objects.exclude(pk__in=before)
    assert [event.event_type for event in added] == [account_deletion.AUDIT_EVENT_TYPE]


def test_the_model_audit_is_on_again_after_a_deletion(browser, django_capture_on_commit_callbacks):
    ada, bob = person(), person("bob@example.test", "Bob", "Builder")
    sign_in(browser, ada)
    delete_with_code(browser, django_capture_on_commit_callbacks, password=PASSWORD)

    TermsAcceptance.objects.create(user=bob, app="example", version="1", document_url="https://example.test/terms")

    assert AuditEvent.objects.filter(event_type__endswith=".termsacceptance.created").count() == 1


@pytest.mark.parametrize("language, words", [("en", "has been deleted"), ("de", "gelöscht"), ("fr", "supprimé")])
def test_the_mail_confirms_to_the_address_in_the_language_without_name_or_link(browser, django_capture_on_commit_callbacks, settings, language, words):
    settings.LANGUAGE_CODE = language
    ada = person()
    sign_in(browser, ada)

    delete_with_code(browser, django_capture_on_commit_callbacks, password=PASSWORD)

    assert len(mail.outbox) == 2  # the code, then the confirmation of the deletion
    message = mail.outbox[-1]
    html, mimetype = message.alternatives[0]
    assert message.to == ["ada@example.test"] and mimetype == "text/html"
    assert "Example App" in message.subject and words in message.subject
    for text in (message.subject, message.body, html):
        assert "Ada" not in text and "Lovelace" not in text
    assert "http" not in message.body and "<a " not in html


def test_a_mail_that_fails_changes_nothing_and_the_log_has_no_address(browser, django_capture_on_commit_callbacks, settings, caplog):
    ada = person()
    sign_in(browser, ada)
    code = mailed_code(browser)  # the code mail goes out; the mail after the deletion then fails
    settings.EMAIL_BACKEND = "tests.test_account_self_deletion.FailingBackend"
    caplog.set_level(logging.WARNING)

    response = delete_account(browser, django_capture_on_commit_callbacks, password=PASSWORD, code=code)

    assert response.status_code == 200 and not User.objects.filter(pk=ada.pk).exists()
    assert any("not sent" in record.getMessage() for record in caplog.records)
    assert "ada@example.test" not in caplog.text and "smtp" not in caplog.text


def test_the_same_address_opens_a_new_account_and_finds_nothing_of_the_old_one(browser, django_capture_on_commit_callbacks):
    ada = person()
    SocialAccount.objects.create(user=ada, provider="google", uid="g-1", extra_data={})
    sign_in(browser, ada)
    delete_with_code(browser, django_capture_on_commit_callbacks, password=PASSWORD)

    again = person()

    assert again.pk != ada.pk
    assert not SocialAccount.objects.filter(user=again).exists() and not RegistrationGrantStub.objects.filter(user=again).exists()
    assert EmailAddress.objects.filter(email="ada@example.test").count() == 1
    assert not AuditEvent.objects.filter(actor=again).exists()


def test_the_audit_record_says_who_deleted_and_when_without_name_or_address(browser, django_capture_on_commit_callbacks):
    ada = person()
    sign_in(browser, ada)
    delete_with_code(browser, django_capture_on_commit_callbacks, password=PASSWORD)

    [event] = AuditEvent.objects.filter(event_type="users.user.self_deleted")

    assert event.actor_id is None and event.metadata == {} and event.message == "" and event.created_at
    stored = json.dumps([event.event_type, event.event_code, event.message, event.metadata])
    assert "Ada" not in stored and "example.test" not in stored


@pytest.mark.parametrize("admin", [False, True], ids=["person", "administrator"])
def test_one_s_own_row_in_the_list_of_accounts_is_refused_for_everybody(browser, monkeypatch, admin):
    monkeypatch.setattr("django_core_micha.auth.views.can_view_users_admin", lambda user, request=None: admin)
    monkeypatch.setattr("django_core_micha.auth.views.can_act_on_user", lambda actor, target: True)
    ada, bob = person(), person("bob@example.test", "Bob", "Builder")
    sign_in(browser, ada)

    own = send(browser, "delete", f"/api/users/{ada.pk}/")

    assert own.status_code == 403
    assert own.json()["code"] == "Auth.ACCOUNT_DELETION_USE_OWN_ROUTE" and "account-deletion" in own.json()["detail"]
    assert User.objects.filter(pk=ada.pk).exists()
    other = send(browser, "delete", f"/api/users/{bob.pk}/")
    assert other.status_code == (204 if admin else 404)  # deleting other people's accounts is unchanged
    assert User.objects.filter(pk=bob.pk).exists() is (not admin)


@pytest.mark.parametrize("admin", [False, True], ids=["person", "administrator"])
def test_with_the_function_off_one_s_own_row_names_another_administrator(browser, settings, monkeypatch, admin):
    settings.ACCOUNT_DELETION_ENABLED = False
    monkeypatch.setattr("django_core_micha.auth.views.can_view_users_admin", lambda user, request=None: admin)
    monkeypatch.setattr("django_core_micha.auth.views.can_act_on_user", lambda actor, target: True)
    ada = person()
    sign_in(browser, ada)

    own = send(browser, "delete", f"/api/users/{ada.pk}/")

    assert own.status_code == 403
    assert own.json()["code"] == "Auth.ACCOUNT_DELETION_BY_OTHER_ADMIN"
    assert "Another administrator" in own.json()["detail"] and "account-deletion" not in own.json()["detail"]
    assert User.objects.filter(pk=ada.pk).exists()


@pytest.mark.parametrize("session", ["impersonating", "support_session", "recovery_level"])
def test_looking_as_another_person_and_the_support_s_session_cannot_delete(browser, django_capture_on_commit_callbacks, session):
    ada = person()
    sign_in(browser, ada)
    if session == "impersonating":
        Policy.impersonating = True
    else:
        stored = browser.session
        stored.update({"dcm_support_session": True} if session == "support_session" else {"auth_level": "recovery"})
        stored.save()
    reason = "impersonating" if session == "impersonating" else "support_session"

    answers = [browser.get(INFO), send(browser, "post", PREPARE), delete_account(browser, django_capture_on_commit_callbacks, password=PASSWORD)]

    for response in answers:
        assert (response.status_code, response.json()) == (403, {"code": "Auth.ACCOUNT_DELETION_NOT_ALLOWED", "reason": reason})
    assert browser.get(CURRENT).json()["account_deletion_offered"] is False
    assert User.objects.filter(pk=ada.pk).exists() and not mail.outbox


def test_the_recovery_login_of_the_support_marks_its_session():
    ada = person()
    request = RequestFactory().post("/recovery-login/")
    request.session = SessionStore()
    recovery = RecoveryRequest.objects.create(user=ada)
    recovery.mark_resolved(RecoveryRequest.Status.APPROVED)

    services.perform_recovery_login(request, ada.email, PASSWORD, recovery.token)

    assert request.session[account_deletion.SUPPORT_SESSION_KEY] is True
