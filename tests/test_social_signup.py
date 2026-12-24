"""Opening an account with Google where registration is open, and the reasons a
sign-in with Google or Microsoft does not end signed in.

Everything runs through the mounted routes with a browser client: the
provider's side is replaced at the two places where the library would call out
(the token exchange and the profile request); the answers are built with the
library's own provider objects.
"""
import json
import logging
import sys
import time
from types import ModuleType, SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount, SocialLogin
from allauth.socialaccount.providers.google.provider import GoogleProvider
from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter
from allauth.socialaccount.providers.microsoft.views import MicrosoftGraphOAuth2Adapter
from allauth.socialaccount.providers.oauth2.client import OAuth2Client
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models.signals import post_save
from django.test import Client
from django.urls import include, path, reverse
from django.utils import timezone
from rest_framework.routers import DefaultRouter

import django_core_micha.auth.signals  # noqa: F401  (the audit receivers)
from django_core_micha.api_urls import urlpatterns as api_urlpatterns
from django_core_micha.auditlog.models import AuditEvent
from django_core_micha.auth.signals import force_auto_connect_on_email_match
from django_core_micha.auth.social_signup import (
    REGISTRATION_LIFETIME_SECONDS,
    SESSION_KEY,
    explain_unconnected_login,
)
from tests.urls_social import UserViewSet

pytestmark = pytest.mark.django_db

User = get_user_model()
BASE = "/api/auth/browser/v1"
SIGNUP = f"{BASE}/auth/provider/signup"
REDIRECT = f"{BASE}/auth/provider/redirect"
SESSION = f"{BASE}/auth/session"
RETURN = "/social-return"
PASSWORD = "Existing-Password-927!"


def registration_policy(*, open_signup=True):
    return SimpleNamespace(
        allow_admin_invite=True,
        allow_self_signup_access_code=False,
        allow_self_signup_open=open_signup,
        allow_self_signup_email_domain=False,
        allow_self_signup_qr=False,
        allowed_email_domains=[],
        required_auth_factor_count=1,
        admin_required_auth_factor_count=1,
        signup_qr_expiry_days=90,
        access_code_single_use=False,
    )


class Profile:
    """The profile an app keeps for each person, reached through ``user.profile``."""

    def __init__(self):
        self.language = "en"
        self.is_new = False
        self.is_invited = False

    def save(self, update_fields=None):
        pass


@pytest.fixture(autouse=True)
def app(social_api, monkeypatch):
    monkeypatch.setattr(UserViewSet, "policy", registration_policy())
    monkeypatch.setattr(UserViewSet, "hook_calls", [])


@pytest.fixture
def profiles(monkeypatch):
    store = {}
    monkeypatch.setattr(User, "profile", property(lambda user: store.get(user.pk)), raising=False)

    def create_profile(sender, instance, created, **kwargs):
        if created:
            store[instance.pk] = Profile()

    uid = "test-social-signup-profile"
    post_save.connect(create_profile, sender=User, weak=False, dispatch_uid=uid)
    yield store
    post_save.disconnect(sender=User, dispatch_uid=uid)


@pytest.fixture
def browser():
    return Client(enforce_csrf_checks=True)


@pytest.fixture
def sign_in(monkeypatch):
    """Sign in with a provider through the redirect and the callback of the API."""
    answers = {}
    monkeypatch.setattr(
        OAuth2Client, "get_access_token",
        lambda self, code, pkce_code_verifier=None: {"access_token": "token"},
    )
    monkeypatch.setattr(GoogleOAuth2Adapter, "_fetch_user_info", lambda self, token: answers["google"])

    def microsoft_login(self, request, app, token, **kwargs):
        return self.get_provider().sociallogin_from_response(request, answers["microsoft"])

    monkeypatch.setattr(MicrosoftGraphOAuth2Adapter, "complete_login", microsoft_login)

    def go(browser, provider, answer=None, callback=None, classic=False, process="login"):
        """The callback's response; ``callback`` replaces the provider's query.

        ``classic`` starts at the library's own page (``/api/accounts/<provider>/login/``)
        instead of the headless redirect.
        """
        answers[provider] = answer
        browser.get("/api/csrf/")
        if classic:
            started = post_form(browser, f"/api/accounts/{provider}/login/", {"process": process})
        else:
            started = post_form(
                browser, REDIRECT, {"provider": provider, "callback_url": RETURN, "process": process}
            )
        assert started.status_code == 302, started.content
        state = parse_qs(urlparse(started["Location"]).query)["state"][0]
        query = {"code": "code", **(callback or {})}
        return browser.get(f"/api/accounts/{provider}/login/callback/", {**query, "state": state})

    return go


def _csrf(browser):
    token = browser.cookies.get("csrftoken")
    return {"HTTP_X_CSRFTOKEN": token.value} if token else {}


def post_form(browser, url, data):
    return browser.post(url, data, **_csrf(browser))


def post_json(browser, url, data=None, **extra):
    return browser.post(
        url, json.dumps(data or {}), content_type="application/json", **_csrf(browser), **extra
    )


def returned(response):
    """The query of the address the sign-in returned to."""
    assert response.status_code == 302, response.content
    address = urlparse(response["Location"])
    assert address.path == RETURN
    return {key: values[0] for key, values in parse_qs(address.query).items()}


def google_person(email, *, verified=True, uid="google-1"):
    return {
        "id": uid, "email": email, "verified_email": verified,
        "given_name": "Ada", "family_name": "Lovelace",
    }


def microsoft_person(email, *, uid="microsoft-1"):
    return {"id": uid, "mail": email, "givenName": "Max", "surname": "Muster"}


def confirmed_account(email):
    user = User.objects.create_user(username=email, email=email, password=PASSWORD)
    EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
    return user


def stored():
    return User.objects.count(), EmailAddress.objects.count(), SocialAccount.objects.count()


def reason(code):
    return {"error": code, "error_process": "login"}


def test_confirmed_google_address_opens_an_account_after_the_confirmation(
    browser, sign_in, profiles
):
    response = sign_in(browser, "google", google_person("Ada@Example.Test"))

    assert returned(response) == reason("signup_available")
    assert stored() == (0, 0, 0)
    read = browser.get(SIGNUP)
    assert read.status_code == 200
    assert [(a["email"], a["verified"]) for a in read.json()["data"]["email"]] == [
        ("ada@example.test", True)
    ]
    assert browser.get(SIGNUP).status_code == 200  # loaded twice
    assert stored() == (0, 0, 0)

    confirmed = post_json(browser, SIGNUP, HTTP_ACCEPT_LANGUAGE="fr-CH,fr;q=0.9")

    assert confirmed.status_code == 200, confirmed.content
    user = User.objects.get(email="ada@example.test")
    assert (user.username, user.first_name, user.last_name) == ("ada@example.test", "Ada", "Lovelace")
    assert not user.has_usable_password()
    address = EmailAddress.objects.get(user=user)
    assert (address.email, address.verified, address.primary) == ("ada@example.test", True, True)
    account = SocialAccount.objects.get(user=user)
    assert (account.provider, account.uid) == ("google", "google-1")
    assert browser.get(SESSION).status_code == 200
    assert profiles[user.pk].language == "fr"
    assert UserViewSet.hook_calls == [
        {"user": user.pk, "context": {}, "is_new": True, "is_invited": True, "language": "fr"}
    ]
    events = set(AuditEvent.objects.filter(actor=user).values_list("event_type", flat=True))
    assert {"users.user.social.added", "users.user.logged_in"} <= events
    assert post_json(browser, SIGNUP).status_code == 409  # one confirmation
    assert User.objects.count() == 1


def test_nothing_is_created_without_the_confirmation_of_the_person(browser, sign_in):
    sign_in(browser, "google", google_person("ada@example.test"))

    elsewhere = Client(enforce_csrf_checks=True)
    elsewhere.get("/api/csrf/")
    assert elsewhere.get(SIGNUP).status_code == 409  # another or an old session
    assert post_json(elsewhere, SIGNUP).status_code == 409

    assert stored() == (0, 0, 0)


def test_confirmation_from_another_page_is_refused(browser, sign_in):
    sign_in(browser, "google", google_person("ada@example.test"))

    refused = browser.post(SIGNUP, "{}", content_type="application/json")  # no CSRF token

    assert refused.status_code == 403
    assert stored() == (0, 0, 0)
    assert post_json(browser, SIGNUP).status_code == 200


def test_the_address_sent_with_the_confirmation_is_not_used(browser, sign_in, mailoutbox):
    taken = confirmed_account("taken@example.test")
    sign_in(browser, "google", google_person("ada@example.test"))

    response = post_json(browser, SIGNUP, {"email": "taken@example.test", "username": "other"})

    assert response.status_code == 200, response.content
    assert sorted(User.objects.values_list("email", flat=True)) == [
        "ada@example.test", "taken@example.test",
    ]
    assert not SocialAccount.objects.filter(user=taken).exists()
    assert [m for m in mailoutbox if "taken@example.test" in m.to] == []


def test_registration_closed_at_the_start_gives_no_account(browser, sign_in, monkeypatch):
    monkeypatch.setattr(UserViewSet, "policy", registration_policy(open_signup=False))

    response = sign_in(browser, "google", google_person("ada@example.test"))

    assert returned(response) == reason("no_account")
    assert browser.get(SIGNUP).status_code == 409
    assert stored() == (0, 0, 0)


def test_registration_closed_in_between_stops_the_started_one(browser, sign_in, monkeypatch):
    sign_in(browser, "google", google_person("ada@example.test"))
    monkeypatch.setattr(UserViewSet, "policy", registration_policy(open_signup=False))

    assert browser.get(SIGNUP).status_code == 403
    assert post_json(browser, SIGNUP).status_code == 403
    assert stored() == (0, 0, 0)


def test_account_that_appears_in_between_is_not_connected(browser, sign_in):
    sign_in(browser, "google", google_person("ada@example.test"))
    appeared = confirmed_account("ADA@Example.Test")

    assert post_json(browser, SIGNUP).status_code == 403

    appeared.refresh_from_db()
    assert appeared.check_password(PASSWORD)
    assert User.objects.count() == 1
    assert not SocialAccount.objects.exists()


def test_unconfirmed_google_address_gives_not_connected(browser, sign_in):
    response = sign_in(browser, "google", google_person("ada@example.test", verified=False))

    assert returned(response) == reason("not_connected")
    assert browser.get(SIGNUP).status_code == 409
    assert stored() == (0, 0, 0)


def test_microsoft_answers_the_same_with_and_without_an_account(browser, sign_in):
    confirmed_account("ada@example.test")
    before = stored()
    other = Client(enforce_csrf_checks=True)

    with_account = returned(sign_in(browser, "microsoft", microsoft_person("ada@example.test")))
    without_account = returned(
        sign_in(other, "microsoft", microsoft_person("nobody@example.test", uid="microsoft-2"))
    )

    assert with_account == without_account == reason("not_connected")
    assert stored() == before
    assert browser.get(SESSION).status_code == 401
    assert other.get(SIGNUP).status_code == 409


def test_invited_account_is_not_connected_and_leads_to_its_invitation(browser, sign_in):
    invited = User.objects.create(username="ada@example.test", email="ada@example.test")
    EmailAddress.objects.create(user=invited, email=invited.email, verified=False, primary=True)

    response = sign_in(browser, "google", google_person("ada@example.test"))

    assert returned(response) == reason("invitation_pending")
    invited.refresh_from_db()
    assert invited.password == ""
    assert not EmailAddress.objects.get(user=invited).verified
    assert not SocialAccount.objects.exists()
    assert browser.get(SESSION).status_code == 401


def test_account_with_an_unconfirmed_address_is_not_connected(browser, sign_in):
    user = User.objects.create_user(username="ada@example.test", email="ada@example.test", password=PASSWORD)
    User.objects.filter(pk=user.pk).update(last_login=timezone.now())
    EmailAddress.objects.create(user=user, email=user.email, verified=False, primary=True)

    response = sign_in(browser, "google", google_person("ada@example.test"))

    assert returned(response) == reason("not_connected")
    user.refresh_from_db()
    assert user.check_password(PASSWORD)  # the library would have wiped it
    assert not SocialAccount.objects.exists()
    assert browser.get(SESSION).status_code == 401


def test_confirmed_account_is_connected_and_signed_in_as_before(browser, sign_in):
    user = confirmed_account("ada@example.test")

    response = sign_in(browser, "google", google_person("ada@example.test"))

    assert returned(response) == {}
    assert SocialAccount.objects.get(user=user).provider == "google"
    assert browser.get(SESSION).status_code == 200


def test_app_with_its_own_registration_serializer_opens_no_account(browser, sign_in, monkeypatch):
    monkeypatch.setattr(UserViewSet, "get_registration_request_serializer", lambda self, *, data: None)

    response = sign_in(browser, "google", google_person("ada@example.test"))

    assert returned(response) == reason("no_account")
    assert browser.get(SIGNUP).status_code == 409
    assert stored() == (0, 0, 0)


def test_the_number_of_registrations_is_limited(browser, sign_in, social_api):
    social_api.ACCOUNT_RATE_LIMITS = {"signup": "1/h/ip"}
    sign_in(browser, "google", google_person("ada@example.test"))
    assert post_json(browser, SIGNUP).status_code == 200

    second = Client(enforce_csrf_checks=True)
    sign_in(second, "google", google_person("bob@example.test", uid="google-2"))

    assert post_json(second, SIGNUP).status_code == 429
    assert not User.objects.filter(email="bob@example.test").exists()


def test_classic_google_sign_in_does_not_reach_an_unconfirmed_address(browser, sign_in):
    user = User.objects.create_user(username="ada@example.test", email="ada@example.test", password=PASSWORD)
    User.objects.filter(pk=user.pk).update(last_login=timezone.now())
    EmailAddress.objects.create(user=user, email=user.email, verified=False, primary=True)

    sign_in(browser, "google", google_person("ada@example.test"), classic=True)

    user.refresh_from_db()
    assert user.check_password(PASSWORD)
    assert not SocialAccount.objects.exists()
    assert not EmailAddress.objects.get(user=user).verified
    assert browser.get(SESSION).status_code == 401


@pytest.mark.parametrize(
    ("invited", "code"), [(False, "not_connected"), (True, "invitation_pending")],
    ids=["used", "invited-unused"],
)
def test_account_with_an_address_but_no_address_row_is_not_reached(browser, sign_in, invited, code):
    if invited:
        user = User.objects.create(username="ada@example.test", email="ada@example.test")
    else:
        user = User.objects.create_user(
            username="ada@example.test", email="ada@example.test", password=PASSWORD
        )
        User.objects.filter(pk=user.pk).update(last_login=timezone.now())
    password = User.objects.get(pk=user.pk).password

    response = sign_in(browser, "google", google_person("ada@example.test"))

    assert returned(response) == reason(code)
    assert not SocialAccount.objects.exists()
    assert not EmailAddress.objects.exists()
    assert User.objects.get(pk=user.pk).password == password
    assert browser.get(SESSION).status_code == 401


def test_force_auto_connect_does_not_connect_among_two_accounts_with_the_address():
    confirmed_account("ada@example.test")
    User.objects.create(username="ada-two", email="ada@example.test")
    connected = []
    sociallogin = SimpleNamespace(
        account=SimpleNamespace(provider="google"),
        is_existing=False,
        email_addresses=[SimpleNamespace(email="ada@example.test", verified=True)],
        connect=lambda request, user: connected.append(user),
    )

    force_auto_connect_on_email_match(None, SimpleNamespace(), sociallogin)

    assert connected == []
    assert not SocialAccount.objects.exists()


def test_token_sign_in_with_an_unconfirmed_address_is_answered_with_the_code(
    browser, monkeypatch
):
    user = User.objects.create_user(username="ada@example.test", email="ada@example.test", password=PASSWORD)
    User.objects.filter(pk=user.pk).update(last_login=timezone.now())
    EmailAddress.objects.create(user=user, email=user.email, verified=False, primary=True)
    monkeypatch.setattr(
        GoogleProvider,
        "verify_token",
        lambda self, request, token: self.sociallogin_from_response(
            request, google_person("ada@example.test")
        ),
    )
    browser.get("/api/csrf/")

    response = post_json(
        browser,
        f"{BASE}/auth/provider/token",
        {
            "provider": "google",
            "process": "login",
            "token": {"id_token": "token", "client_id": "test-google-client"},
        },
    )

    assert response.status_code == 400, response.content
    assert [error["code"] for error in response.json()["errors"]] == ["not_connected"]
    user.refresh_from_db()
    assert user.check_password(PASSWORD)
    assert not SocialAccount.objects.exists()
    assert browser.get(SESSION).status_code == 401


def test_address_added_to_another_account_does_not_lead_into_it(browser, sign_in):
    owner = confirmed_account("owner@example.test")
    browser.force_login(owner)
    browser.get("/api/csrf/")
    added = post_json(browser, f"{BASE}/account/email", {"email": "bob@example.test"})
    assert added.status_code == 200, added.content
    assert not EmailAddress.objects.get(user=owner, email="bob@example.test").verified
    before = stored()

    bob = Client(enforce_csrf_checks=True)
    sign_in(bob, "google", google_person("bob@example.test", uid="google-2"), classic=True)

    assert bob.get(SESSION).status_code == 401
    assert stored() == before
    assert not SocialAccount.objects.filter(user=owner).exists()
    assert not EmailAddress.objects.get(user=owner, email="bob@example.test").verified


def test_started_registration_is_not_open_to_the_classic_signup_page(browser, sign_in):
    sign_in(browser, "google", google_person("ada@example.test"))
    assert "socialaccount_sociallogin" not in browser.session  # the library's own key
    confirmed_account("ada@example.test")  # the library now finds the address open
    before = stored()
    page = "/api/accounts/3rdparty/signup/"

    read = browser.get(page)
    posted = post_form(browser, page, {"email": "other@example.test"})

    assert (read.status_code, posted.status_code) == (302, 302)
    assert read["Location"] == posted["Location"] == reverse("account_login")
    assert stored() == before
    assert not User.objects.filter(email="other@example.test").exists()
    assert browser.get(SESSION).status_code == 401


@pytest.mark.parametrize(
    ("callback", "code"),
    [({"error": "access_denied"}, "cancelled"), ({"error": "server_error"}, "unknown")],
)
def test_other_failures_keep_their_codes(browser, sign_in, callback, code):
    response = sign_in(browser, "google", google_person("ada@example.test"), callback=callback)

    assert returned(response) == reason(code)
    assert stored() == (0, 0, 0)


def tamper(browser, change):
    session = browser.session
    session[SESSION_KEY] = change(session[SESSION_KEY])
    session.save()


def test_two_accounts_with_the_address_none_confirmed_end_with_a_reason(browser, sign_in):
    for name in ("ada-one", "ada-two"):
        user = User.objects.create_user(username=name, email="ada@example.test", password=PASSWORD)
        User.objects.filter(pk=user.pk).update(last_login=timezone.now())
    EmailAddress.objects.create(
        user=User.objects.get(username="ada-one"), email="ada@example.test", verified=False
    )
    before = stored()

    response = sign_in(browser, "google", google_person("ada@example.test"))

    assert returned(response) == reason("not_connected")
    assert stored() == before
    assert browser.get(SESSION).status_code == 401


def test_started_registration_expires_after_fifteen_minutes(browser, sign_in, monkeypatch):
    sign_in(browser, "google", google_person("ada@example.test"))
    assert browser.get(SIGNUP).status_code == 200
    later = time.time() + REGISTRATION_LIFETIME_SECONDS + 1
    monkeypatch.setattr(
        "django_core_micha.auth.social_signup.time", SimpleNamespace(time=lambda: later)
    )

    assert browser.get(SIGNUP).status_code == 409
    assert post_json(browser, SIGNUP).status_code == 409
    assert stored() == (0, 0, 0)


def test_reading_an_expired_started_registration_removes_it_from_the_session(
    browser, sign_in, monkeypatch
):
    sign_in(browser, "google", google_person("ada@example.test"))
    assert SESSION_KEY in browser.session
    later = time.time() + REGISTRATION_LIFETIME_SECONDS + 1
    monkeypatch.setattr(
        "django_core_micha.auth.social_signup.time", SimpleNamespace(time=lambda: later)
    )

    assert browser.get(SIGNUP).status_code == 409

    assert SESSION_KEY not in browser.session


def test_a_password_sign_in_discards_the_started_registration(browser, sign_in):
    confirmed_account("bob@example.test")
    sign_in(browser, "google", google_person("ada@example.test"))
    assert SESSION_KEY in browser.session

    login = post_json(browser, f"{BASE}/auth/login", {"email": "bob@example.test", "password": PASSWORD})

    assert login.status_code == 200, login.content
    assert SESSION_KEY not in browser.session
    assert not User.objects.filter(email="ada@example.test").exists()


def test_a_later_provider_sign_in_discards_the_started_registration(browser, sign_in):
    sign_in(browser, "google", google_person("ada@example.test"))
    assert SESSION_KEY in browser.session

    response = sign_in(browser, "microsoft", microsoft_person("bob@example.test"))

    assert returned(response) == reason("not_connected")
    assert SESSION_KEY not in browser.session
    assert browser.get(SIGNUP).status_code == 409


@pytest.mark.parametrize(
    "change",
    [
        lambda value: "garbage",
        lambda value: value["login"],  # no time with it
        lambda value: {"login": value["login"]},  # undated
        lambda value: {**value, "started": "yesterday"},
        lambda value: {**value, "login": "unreadable"},
    ],
    ids=["text", "bare-login", "undated", "bad-time", "bad-login"],
)
def test_an_unreadable_started_registration_is_none(browser, sign_in, change):
    sign_in(browser, "google", google_person("ada@example.test"))
    tamper(browser, change)

    assert browser.get(SIGNUP).status_code == 409
    assert post_json(browser, SIGNUP).status_code == 409
    assert stored() == (0, 0, 0)


def test_a_signed_in_request_cannot_confirm(browser, sign_in):
    owner = confirmed_account("owner@example.test")
    sign_in(browser, "google", google_person("ada@example.test"))
    started = browser.session[SESSION_KEY]
    browser.force_login(owner)
    session = browser.session
    session[SESSION_KEY] = started  # signing in discarded it; put it back
    session.save()
    before = stored()

    assert browser.get(SIGNUP).status_code == 409
    assert post_json(browser, SIGNUP).status_code == 409

    assert stored() == before
    assert not User.objects.filter(email="ada@example.test").exists()


def test_another_headless_client_gets_no_signup_available():
    def sign_in_with(client):
        request = SimpleNamespace(
            session={}, allauth=SimpleNamespace(headless=SimpleNamespace(client=client))
        )
        sociallogin = SimpleNamespace(
            account=SimpleNamespace(provider="google"),
            email_addresses=[SimpleNamespace(email="ada@example.test", verified=True)],
            is_headless=True,
            is_existing=False,
            state={"process": "login"},
            serialize=lambda: {},
        )
        with pytest.raises(ValidationError) as caught:
            explain_unconnected_login(request, sociallogin)
        return caught.value.code, SESSION_KEY in request.session

    assert sign_in_with("browser") == ("signup_available", True)
    assert sign_in_with("app") == ("no_account", False)


def mount(monkeypatch, settings, *viewsets):
    """Serve the core's routes with exactly these user viewsets."""
    router = DefaultRouter()
    for index, viewset in enumerate(viewsets):
        router.register(rf"people{index}", viewset, basename=f"people{index}")
    module = ModuleType("tests.urls_social_mounted")
    module.urlpatterns = [
        path("api/", include(api_urlpatterns)),
        path("api/users/", include(router.urls)),
    ]
    monkeypatch.setitem(sys.modules, module.__name__, module)
    settings.ROOT_URLCONF = module.__name__


class OtherUserViewSet(UserViewSet):
    pass


@pytest.mark.parametrize("viewsets", [(), (UserViewSet, OtherUserViewSet)], ids=["none", "two"])
def test_no_single_user_viewset_mounted_opens_no_account(
    browser, sign_in, monkeypatch, settings, viewsets
):
    mount(monkeypatch, settings, *viewsets)

    response = sign_in(browser, "google", google_person("ada@example.test"))

    assert returned(response) == reason("no_account")
    assert browser.get(SIGNUP).status_code == 409
    assert stored() == (0, 0, 0)


def test_a_database_conflict_is_refused_and_leaves_nothing(browser, sign_in, monkeypatch, caplog):
    sign_in(browser, "google", google_person("ada@example.test"))

    def lost_the_race(self, request, *args, **kwargs):
        raise IntegrityError("duplicate key for ada@example.test")

    monkeypatch.setattr(SocialLogin, "save", lost_the_race)
    caplog.set_level(logging.WARNING, logger="django_core_micha.auth.social_signup")

    assert post_json(browser, SIGNUP).status_code == 403

    assert stored() == (0, 0, 0)
    assert "IntegrityError" in caplog.text
    assert "ada@example.test" not in caplog.text
    assert browser.get(SIGNUP).status_code == 409


def test_an_address_too_long_for_the_username_opens_no_account(browser, sign_in):
    address = "a" * (User._meta.get_field("username").max_length) + "@example.test"

    response = sign_in(browser, "google", google_person(address))

    assert returned(response) == reason("no_account")
    assert browser.get(SIGNUP).status_code == 409
    assert stored() == (0, 0, 0)


def test_connecting_while_signed_in_is_not_turned_into_a_reason(browser, sign_in):
    owner = confirmed_account("owner@example.test")
    browser.force_login(owner)

    response = sign_in(
        browser, "google", google_person("ada@example.test"), process="connect"
    )

    assert returned(response) == {}
    assert SocialAccount.objects.get(user=owner).uid == "google-1"
    assert SESSION_KEY not in browser.session
    assert not User.objects.filter(email="ada@example.test").exists()


def test_after_the_confirmation_the_security_level_is_the_default_one(browser, sign_in, settings):
    sign_in(browser, "google", google_person("ada@example.test"))

    assert post_json(browser, SIGNUP).status_code == 200

    assert browser.session.get("auth_level") == settings.SECURITY_DEFAULT_LEVEL


def test_a_person_who_removed_the_connection_is_connected_again_at_the_same_address(
    browser, sign_in
):
    user = confirmed_account("ada@example.test")
    assert returned(sign_in(browser, "google", google_person("ada@example.test"))) == {}
    removed = browser.delete(
        f"{BASE}/account/providers",
        json.dumps({"provider": "google", "account": "google-1"}),
        content_type="application/json",
        **_csrf(browser),
    )
    assert removed.status_code == 200, removed.content
    assert not SocialAccount.objects.filter(user=user).exists()

    again = Client(enforce_csrf_checks=True)
    response = sign_in(again, "google", google_person("ada@example.test"))

    assert returned(response) == {}
    assert SocialAccount.objects.get(user=user).provider == "google"
    assert again.get(SESSION).status_code == 200
