"""Changes that can take over an account need a confirmation that is at most five minutes old.

Everything runs through the mounted routes with a browser client. The settings are the
ones ``settings_base`` gives (the test settings do not take them over by themselves). The
limit on codes is the core's own and always on.
"""
import ast
import json
import pathlib
import re
import sys
import time
from types import ModuleType, SimpleNamespace

import pytest
from allauth.account.internal.flows import code_verification
from allauth.account.internal.flows import reauthentication as library
from allauth.account.internal.flows.reauthenticate_by_code import REAUTHENTICATION_CODE_SESSION_KEY
from allauth.account.models import EmailAddress
from allauth.mfa import app_settings as mfa_settings
from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, generate_totp_secret, hotp_value
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, RequestFactory
from django.urls import include, path
from rest_framework.routers import DefaultRouter

import django_core_micha
from django_core_micha.api_urls import urlpatterns as api_urlpatterns
from django_core_micha.auth.account_password import has_password
from django_core_micha.auth.reauthentication import send_code
from django_core_micha.invitations.mixins import InviteActionsMixin
from django_core_micha.auth.serializers import BaseUserSerializer
from django_core_micha.auth.views import BaseUserViewSet
from tests.test_account_deletion_confirmation import sign_in, with_passkey, with_password, without_password
from tests.test_account_without_password import google_account, reset_mails  # noqa: F401  (fixture)
from tests.test_social_signup import google_person, returned
from tests.test_social_signup import sign_in as provider_login  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db

User = get_user_model()
BASE = "/api/auth/browser/v1"
ADDRESSES = f"{BASE}/account/email"
CHANGE_PASSWORD = f"{BASE}/account/password/change"
PROVIDERS = f"{BASE}/account/providers"
PASSWORD_WAY = f"{BASE}/auth/reauthenticate"
CODE_REQUEST = f"{BASE}/auth/reauthenticate/code/request"
CODE_CONFIRM = f"{BASE}/auth/reauthenticate/code/confirm"
RESEND = f"{BASE}/auth/reauthenticate/code/resend"
TWO_FACTOR = f"{BASE}/auth/2fa/reauthenticate"
PASSKEY = f"{BASE}/auth/webauthn/reauthenticate"
SESSION = f"{BASE}/auth/session"
ASK = "/api/users/reauthentication/"
CURRENT = "/api/users/current/"
RETURN = "/social-return"
PASSWORD = "Existing-Password-927!"
NEW_PASSWORD = "Brand-New-Password-927!"
FIRST = "ada@example.test"
SECOND = "second@example.test"
JSON = "application/json"


@pytest.fixture(autouse=True)
def app(social_api):
    social_api.ACCOUNT_REAUTHENTICATION_REQUIRED = True
    social_api.ACCOUNT_REAUTHENTICATION_TIMEOUT = 300
    social_api.ACCOUNT_LOGIN_BY_CODE_FORMAT = {"length": 6, "numeric": True, "dashed": False}
    social_api.ACCOUNT_LOGIN_BY_CODE_TIMEOUT = 600
    social_api.ACCOUNT_LOGIN_BY_CODE_MAX_ATTEMPTS = 5
    # The core's own limit on codes is always on and needs no setting; the library's own
    # per-minute limit on asking for a code is set high so that it does not interfere.
    social_api.ACCOUNT_RATE_LIMITS = {"request_login_code": "100/m/key"}
    social_api.ENV_TYPE = "production"
    social_api.PROJECT_NAME = "Example App"
    social_api.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    social_api.LANGUAGE_CODE = "en"
    mail.outbox = []


@pytest.fixture
def browser():
    return Client(enforce_csrf_checks=True)


def send(browser, method, url, data=None):
    token = browser.cookies.get("csrftoken")
    extra = {"HTTP_X_CSRFTOKEN": token.value} if token else {}
    return getattr(browser, method)(url, json.dumps(data or {}), content_type=JSON, **extra)


def shifted(patcher, module, seconds):
    """Let ``module`` see the time ``seconds`` later."""
    real = time.time
    patcher.setattr(module, "time", SimpleNamespace(time=lambda: real() + seconds))


def refused(response, *ids):
    """The ``401`` of the library with the ways this account can confirm."""
    assert response.status_code == 401, response.content
    assert [flow["id"] for flow in response.json()["data"]["flows"]] == list(ids)


def ways(user):
    return ("reauthenticate", "reauthenticate_by_code") if has_password(user) else ("reauthenticate_by_code",)


def mailed_code(browser, email=FIRST):
    before = len(mail.outbox)
    response = send(browser, "post", CODE_REQUEST, {"email": email})
    assert response.status_code == 200, response.content
    assert len(mail.outbox) == before + 1
    return re.search(r"\b\d{6}\b", mail.outbox[-1].body).group()


def confirm_by_code(browser, code):
    return send(browser, "post", CODE_CONFIRM, {"code": code})


def confirm(browser, user):
    """Confirm the way this account can: the password, else a code by mail."""
    if has_password(user):
        response = send(browser, "post", PASSWORD_WAY, {"password": PASSWORD})
    else:
        response = confirm_by_code(browser, mailed_code(browser, user.email))
    assert response.status_code == 200, response.content


# --- the changes -------------------------------------------------------------------------


def with_second_address():
    ada = with_password()
    EmailAddress.objects.create(user=ada, email=SECOND, verified=True, primary=False)
    return ada


def with_provider():
    ada = with_password()
    SocialAccount.objects.create(user=ada, provider="google", uid="google-1", extra_data={})
    return ada


def second_is_primary():
    return EmailAddress.objects.get(email=SECOND).primary


def password_is_set(ada):
    ada.refresh_from_db()
    return has_password(ada)


SCENARIOS = {
    "add_address": (
        with_password,
        lambda browser, ada: send(browser, "post", ADDRESSES, {"email": "new@example.test"}),
        lambda ada: EmailAddress.objects.filter(email="new@example.test").exists(),
    ),
    "remove_address": (
        with_second_address,
        lambda browser, ada: send(browser, "delete", ADDRESSES, {"email": SECOND}),
        lambda ada: not EmailAddress.objects.filter(email=SECOND).exists(),
    ),
    "choose_address": (
        with_second_address,
        lambda browser, ada: send(browser, "patch", ADDRESSES, {"email": SECOND, "primary": True}),
        lambda ada: second_is_primary(),
    ),
    "first_password": (
        lambda: without_password(provider=None),
        lambda browser, ada: send(browser, "post", CHANGE_PASSWORD, {"new_password": NEW_PASSWORD}),
        password_is_set,
    ),
    "disconnect_provider": (
        with_provider,
        lambda browser, ada: send(browser, "delete", PROVIDERS, {"provider": "google", "account": "google-1"}),
        lambda ada: not SocialAccount.objects.filter(user=ada).exists(),
    ),
}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_a_change_needs_a_confirmation_of_at_most_five_minutes(browser, monkeypatch, name):
    make, change, done = SCENARIOS[name]
    ada = make()
    sign_in(browser, ada)

    refused(change(browser, ada), *ways(ada))  # a fresh sign-in is no confirmation
    assert not done(ada)
    confirm(browser, ada)
    with monkeypatch.context() as late:
        shifted(late, library, 301)
        refused(change(browser, ada), *ways(ada))
    assert not done(ada)

    response = change(browser, ada)

    assert response.status_code == 200, response.content
    assert done(ada)


def test_connecting_a_provider_needs_a_confirmation(browser, provider_login):
    ada = with_password()
    sign_in(browser, ada)

    response = provider_login(browser, "google", google_person(FIRST), process="connect")

    assert returned(response).items() >= {
        "error": "reauthentication_required", "error_process": "connect"
    }.items()
    assert not SocialAccount.objects.filter(user=ada).exists()
    confirm(browser, ada)
    again = provider_login(browser, "google", google_person(FIRST), process="connect")
    assert returned(again) == {}
    assert SocialAccount.objects.get(user=ada).provider == "google"


@pytest.mark.parametrize("way", ["password", "code", "totp", "recovery_code", "passkey"])
def test_each_way_to_confirm_opens_a_change(browser, monkeypatch, way):
    # With a second step on, the library itself refuses adding an address; removing one is the change.
    ada = with_passkey(monkeypatch) if way == "passkey" else with_password()
    EmailAddress.objects.create(user=ada, email=SECOND, verified=True, primary=False)
    secret = generate_totp_secret()
    TOTP.activate(ada, secret)
    recovery = RecoveryCodes.activate(ada)
    sign_in(browser, ada)
    remove = {"email": SECOND}
    refused_flows = send(browser, "delete", ADDRESSES, remove)
    assert refused_flows.status_code == 401
    assert EmailAddress.objects.filter(email=SECOND).exists()

    if way == "password":
        answer = send(browser, "post", PASSWORD_WAY, {"password": PASSWORD})
    elif way == "code":
        answer = confirm_by_code(browser, mailed_code(browser))
    elif way == "totp":
        value = format_hotp_value(hotp_value(secret, int(time.time()) // mfa_settings.TOTP_PERIOD))
        answer = send(browser, "post", TWO_FACTOR, {"code": value})
    elif way == "recovery_code":
        answer = send(browser, "post", TWO_FACTOR, {"code": recovery.get_unused_codes()[0]})
    else:
        answer = send(browser, "post", PASSKEY, {"credential": {"id": "x"}})
    assert answer.status_code == 200, answer.content

    assert send(browser, "delete", ADDRESSES, remove).status_code == 200
    assert not EmailAddress.objects.filter(email=SECOND).exists()


# --- the code by mail --------------------------------------------------------------------


def test_the_code_goes_only_to_a_confirmed_address_of_the_own_account(browser):
    ada = with_password()
    EmailAddress.objects.create(user=ada, email=SECOND, verified=False, primary=False)
    with_password("bea@example.test")
    sign_in(browser, ada)

    for address in (SECOND, "bea@example.test", "nobody@example.test"):
        assert send(browser, "post", CODE_REQUEST, {"email": address}).status_code == 400
    assert not mail.outbox

    code = mailed_code(browser)

    assert re.fullmatch(r"\d{6}", code) and mail.outbox[0].to == [FIRST]


@pytest.mark.parametrize("how", ["tries", "time", "removed", "unconfirmed", "other_session", "used"])
def test_a_code_works_once_for_a_short_time_in_its_own_session(browser, monkeypatch, how):
    ada = with_second_address()
    sign_in(browser, ada)
    code = mailed_code(browser, SECOND if how in ("removed", "unconfirmed") else FIRST)
    session = browser
    if how == "tries":
        wrong = "111111" if code != "111111" else "222222"
        for _ in range(5):
            assert confirm_by_code(browser, wrong).status_code == 400
    elif how == "removed":
        EmailAddress.objects.filter(email=SECOND).delete()
    elif how == "unconfirmed":
        EmailAddress.objects.filter(email=SECOND).update(verified=False)
    elif how == "other_session":
        session = Client(enforce_csrf_checks=True)
        sign_in(session, ada)
    elif how == "used":
        assert confirm_by_code(browser, code).status_code == 200

    if how == "time":
        with monkeypatch.context() as late:
            shifted(late, code_verification, 601)
            response = confirm_by_code(session, code)
    else:
        response = confirm_by_code(session, code)

    assert response.status_code == 409
    if how != "used":
        assert browser.get(ASK).status_code == 401


def test_more_than_five_codes_an_hour_are_refused_also_when_asked_again(browser):
    ada = with_second_address()
    sign_in(browser, ada)
    for _ in range(5):
        mailed_code(browser)

    again = send(browser, "post", CODE_REQUEST, {"email": FIRST})
    other_address = send(browser, "post", CODE_REQUEST, {"email": SECOND})

    assert (again.status_code, other_address.status_code) == (429, 429)
    assert len(mail.outbox) == 5  # five codes, each counted once


def test_resending_counts_against_the_same_five_codes_an_hour(browser, social_api):
    social_api.ACCOUNT_LOGIN_BY_CODE_SUPPORTS_RESEND = True  # two resends per code asked for
    ada = with_password()
    sign_in(browser, ada)
    mailed_code(browser)
    for _ in range(2):
        assert send(browser, "post", RESEND).status_code == 200
    mailed_code(browser)
    assert send(browser, "post", RESEND).status_code == 200
    assert len(mail.outbox) == 5
    current = re.search(r"\b\d{6}\b", mail.outbox[-1].body).group()

    assert send(browser, "post", RESEND).status_code == 429

    assert len(mail.outbox) == 5
    assert confirm_by_code(browser, current).status_code == 200  # the earlier code stayed as it was


def test_the_limit_on_codes_stays_on_when_the_app_switches_the_library_limits_off(browser, social_api):
    social_api.ACCOUNT_RATE_LIMITS = False
    sign_in(browser, with_password())
    for _ in range(5):
        mailed_code(browser)

    sixth = send(browser, "post", CODE_REQUEST, {"email": FIRST})

    assert sixth.status_code == 429
    assert len(mail.outbox) == 5


@pytest.mark.parametrize(
    "language, subject, advice",
    [
        ("en", "confirmation code", "If you did not ask for it"),
        ("de", "Bestätigungscode", "Wenn du ihn nicht angefordert hast"),
        ("fr", "code de confirmation", "Si tu ne l'as pas demandé"),
    ],
)
def test_the_mail_is_written_like_the_other_account_mails(browser, settings, language, subject, advice):
    settings.LANGUAGE_CODE = language
    sign_in(browser, with_password())

    code = mailed_code(browser)

    [message] = mail.outbox
    html, mimetype = message.alternatives[0]
    assert mimetype == "text/html" and code in message.body and code in html
    assert subject in message.subject and "Example App" in message.subject
    assert advice in message.body
    assert "http" not in message.body and "<a " not in html


# --- asking first ------------------------------------------------------------------------


def test_the_question_answers_without_changing_anything_or_extending_a_confirmation(browser, monkeypatch):
    ada = with_password()
    sign_in(browser, ada)
    refused(browser.get(ASK), *ways(ada))

    confirm(browser, ada)
    with monkeypatch.context() as soon:
        shifted(soon, library, 200)
        asked = browser.get(ASK)
        assert (asked.status_code, asked.content) == (204, b"")
    with monkeypatch.context() as late:
        shifted(late, library, 301)  # not later than the confirmation, whatever was asked in between
        refused(browser.get(ASK), *ways(ada))


def test_an_account_that_cannot_confirm_gets_an_empty_list(browser):
    ada = User.objects.create_user(username=FIRST, email=FIRST, password=None)
    EmailAddress.objects.create(user=ada, email=FIRST, verified=False, primary=True)
    sign_in(browser, ada)

    refused(browser.get(ASK))
    assert send(browser, "post", ADDRESSES, {"email": "new@example.test"}).status_code == 401


def test_the_question_is_for_signed_in_people(browser):
    assert browser.get(ASK).status_code in (401, 403)


# --- what stays as it is -----------------------------------------------------------------


@pytest.mark.parametrize("role", ["member", "administrator", "superuser"])
def test_the_own_address_does_not_change_through_the_user_routes(client, monkeypatch, settings, role):
    monkeypatch.setattr(
        "django_core_micha.auth.views.can_view_users_admin", lambda user, request=None: role != "member"
    )
    ada = with_password()
    if role == "superuser":
        User.objects.filter(pk=ada.pk).update(is_superuser=True, is_staff=True)
    client.force_login(ada)

    response = client.patch(CURRENT, json.dumps({"email": "new@example.test"}), content_type=JSON)

    assert response.status_code == 400
    ada.refresh_from_db()
    assert ada.email == FIRST
    assert "email" in BaseUserSerializer.Meta.read_only_fields

    # The detail route of an app's viewset, with the core's serializer.
    class DetailSerializer(BaseUserSerializer):
        # The test app's users have no profile, which `get_can_manage` needs.
        class Meta(BaseUserSerializer.Meta):
            fields = ["id", "email", "first_name", "last_name"]

    class DetailViewSet(BaseUserViewSet):
        serializer_class = DetailSerializer

    router = DefaultRouter()
    router.register(r"", DetailViewSet, basename="user")
    module = ModuleType("tests.urls_reauthentication_detail")
    module.urlpatterns = [path("api/", include(api_urlpatterns)), path("api/users/", include(router.urls))]
    monkeypatch.setitem(sys.modules, module.__name__, module)
    settings.ROOT_URLCONF = module.__name__

    detail = client.patch(f"/api/users/{ada.pk}/", json.dumps({"email": "new@example.test"}), content_type=JSON)

    assert detail.status_code == (400 if role == "member" else 200), detail.content
    ada.refresh_from_db()
    assert ada.email == FIRST
    assert not EmailAddress.objects.filter(email="new@example.test").exists()


def test_a_first_password_by_link_and_a_first_sign_in_with_google_need_no_confirmation(
    client, reset_mails, provider_login  # noqa: F811
):
    ada = google_account(FIRST)
    assert client.post("/api/users/reset-request/", {"email": FIRST}, content_type=JSON).status_code == 200
    [(_user, url)] = reset_mails
    uid, token = re.search(r"/reset/([^/]+)/([^/]+)/", url).groups()

    done = client.post(f"/api/users/password-reset/{uid}/{token}/", {"new_password": NEW_PASSWORD}, content_type=JSON)

    assert done.status_code == 200, done.content
    ada.refresh_from_db()
    assert ada.check_password(NEW_PASSWORD)
    signed_in = Client(enforce_csrf_checks=True)
    assert returned(provider_login(signed_in, "google", google_person(FIRST))) == {}
    assert signed_in.get(SESSION).status_code == 200


def test_a_first_password_through_an_invitation_link_needs_no_confirmation(client, reset_mails):  # noqa: F811
    invited = User.objects.create_user(username=FIRST, email=FIRST, password=None)
    EmailAddress.objects.create(user=invited, email=FIRST, verified=False, primary=True)
    assert invited.last_login is None
    url = InviteActionsMixin()._build_frontend_url(RequestFactory().get("/"), invited, is_new_user=True)
    uid, token = re.search(r"/invite/([^/]+)/([^/]+)/", url).groups()

    done = client.post(f"/api/users/password-reset/{uid}/{token}/", {"new_password": NEW_PASSWORD}, content_type=JSON)

    assert done.status_code == 200, done.content
    invited.refresh_from_db()
    assert invited.check_password(NEW_PASSWORD)
    assert EmailAddress.objects.get(email=FIRST).verified


# --- the settings, the tries and what is kept ----------------------------------------------


def test_settings_base_sets_the_five_values():
    wanted = {
        "ACCOUNT_REAUTHENTICATION_REQUIRED": True,
        "ACCOUNT_REAUTHENTICATION_TIMEOUT": 300,
        "ACCOUNT_LOGIN_BY_CODE_FORMAT": {"length": 6, "numeric": True, "dashed": False},
        "ACCOUNT_LOGIN_BY_CODE_TIMEOUT": 600,
        "ACCOUNT_LOGIN_BY_CODE_MAX_ATTEMPTS": 5,
    }
    source = pathlib.Path(django_core_micha.__file__).parent / "settings" / "settings_base.py"
    found = {}
    for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in wanted:
                    found[target.id] = ast.literal_eval(node.value)

    assert found == wanted


def forget_failed_tries(browser):
    """What parallel requests amount to: the session count never grows."""
    session = browser.session
    state = session[REAUTHENTICATION_CODE_SESSION_KEY]
    state["failed_attempts"] = 0
    session[REAUTHENTICATION_CODE_SESSION_KEY] = state
    session.save()


def classic_post(browser, url, data):
    return browser.post(url, data, HTTP_X_CSRFTOKEN=browser.cookies["csrftoken"].value)


def test_five_tries_per_code_hold_when_the_session_count_does_not_and_for_both_routes(browser):
    sign_in(browser, with_password())
    code = mailed_code(browser)
    wrong = "111111" if code != "111111" else "222222"
    classic_confirm = "/api/accounts/reauthenticate/code/confirm/"

    for number in range(5):
        if number < 3:
            assert confirm_by_code(browser, wrong).status_code == 400
        else:
            assert classic_post(browser, classic_confirm, {"code": wrong}).status_code == 200  # the form again
        forget_failed_tries(browser)

    assert confirm_by_code(browser, code).status_code == 400
    assert browser.get(ASK).status_code == 401
    classic = classic_post(browser, classic_confirm, {"code": code})
    assert classic.status_code == 200  # the form again, not a redirect
    assert browser.get(ASK).status_code == 401


def test_a_change_refused_on_the_classic_pages_is_not_run_after_the_next_confirmation(browser):
    sign_in(browser, with_password())

    refused_change = classic_post(browser, "/api/accounts/email/", {"email": "new@example.test", "action_add": ""})
    assert refused_change.status_code == 302
    assert not EmailAddress.objects.filter(email="new@example.test").exists()

    confirmed = classic_post(
        browser, "/api/accounts/reauthenticate/?next=/api/accounts/email/", {"password": PASSWORD}
    )

    assert confirmed.status_code == 302
    assert browser.get(ASK).status_code == 204
    assert not EmailAddress.objects.filter(email="new@example.test").exists()


def test_a_code_mail_that_cannot_be_sent_answers_503_and_logs_no_address(browser, monkeypatch, caplog):
    def broken(**kwargs):
        raise RuntimeError(f"cannot reach the server for {FIRST}")

    monkeypatch.setattr("django_core_micha.invitations.emails.send_reauthentication_code_email", broken)
    sign_in(browser, with_password())

    with caplog.at_level("DEBUG"):
        response = send(browser, "post", CODE_REQUEST, {"email": FIRST})

    assert response.status_code == 503
    assert browser.get(ASK).status_code == 401
    assert FIRST not in caplog.text


def test_send_code_sends_nothing_for_an_unconfirmed_or_foreign_address(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "django_core_micha.invitations.emails.send_reauthentication_code_email", lambda **kwargs: sent.append(kwargs)
    )
    ada = with_password()
    EmailAddress.objects.create(user=ada, email=SECOND, verified=False, primary=False)
    with_password("bea@example.test")
    context = {"request": SimpleNamespace(user=ada), "code": "123456"}

    for address in (SECOND, "bea@example.test", "nobody@example.test"):
        send_code(context, address)

    assert sent == [] and not mail.outbox


def test_one_confirmation_opens_two_different_changes(browser):
    ada = with_second_address()
    sign_in(browser, ada)
    confirm(browser, ada)

    assert send(browser, "post", ADDRESSES, {"email": "new@example.test"}).status_code == 200
    assert send(browser, "delete", ADDRESSES, {"email": SECOND}).status_code == 200

    assert EmailAddress.objects.filter(email="new@example.test").exists()
    assert not EmailAddress.objects.filter(email=SECOND).exists()


def test_changing_an_existing_password_needs_no_confirmation(browser):
    ada = with_password()
    sign_in(browser, ada)

    response = send(browser, "post", CHANGE_PASSWORD, {"current_password": PASSWORD, "new_password": NEW_PASSWORD})

    assert response.status_code == 200, response.content
    ada.refresh_from_db()
    assert ada.check_password(NEW_PASSWORD)


def test_a_newly_asked_code_ends_the_earlier_one(browser):
    sign_in(browser, with_password())
    earlier = mailed_code(browser)
    newer = mailed_code(browser)
    assert earlier != newer

    assert confirm_by_code(browser, earlier).status_code == 400
    assert browser.get(ASK).status_code == 401
    assert confirm_by_code(browser, newer).status_code == 200
    assert browser.get(ASK).status_code == 204


def test_the_refusal_lists_the_recipients_and_the_types_of_the_account(browser):
    ada = with_second_address()
    TOTP.activate(ada, generate_totp_secret())
    sign_in(browser, ada)

    response = send(browser, "delete", ADDRESSES, {"email": SECOND})

    assert response.status_code == 401
    body = response.json()
    flows = {flow["id"]: flow for flow in body["data"]["flows"]}
    assert list(flows) == ["reauthenticate", "reauthenticate_by_code", "mfa_reauthenticate"]
    assert flows["reauthenticate_by_code"]["recipients"] == [{"email": FIRST}, {"email": SECOND}]
    assert flows["mfa_reauthenticate"]["types"] == ["totp"]
    assert body["meta"]["is_authenticated"] is True
