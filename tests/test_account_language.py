"""A registration takes the language of the page, an invitation that of the app.

The test app has no profile model: the profiles here are plain objects reached
through ``user.profile``, created the way a consuming app would create them.
"""
import re
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.db.models.signals import post_save
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.throttling import ScopedRateThrottle

from django_core_micha.auth.policy import (
    SIGNUP_MODE_ACCESS_CODE,
    SIGNUP_MODE_EMAIL_DOMAIN,
    SIGNUP_MODE_OPEN,
    SIGNUP_MODE_QR,
    create_pending_registration_token,
    create_signup_context_token,
    decode_pending_registration_token,
)
from django_core_micha.auth.signals import registration_completed
from django_core_micha.auth.views import BaseUserViewSet
from django_core_micha.emails import email_texts
from django_core_micha.invitations.models import AccessCode
from django_core_micha.invitations.views import PasswordResetConfirmView

pytestmark = pytest.mark.django_db

User = get_user_model()
PASSWORD = "Valid-Account-Password-927!"
PROJECT = "Example App"


class Profile:
    def __init__(self, language):
        if language is not None:  # None: the app's profile stores no language
            self.language = language
        self.is_new = True
        self.is_invited = False
        self.saves = []  # the update_fields of each save

    def save(self, update_fields=None):
        self.saves.append(update_fields)


class Users(BaseUserViewSet):
    def get_auth_policy(self):
        return SimpleNamespace(
            allow_admin_invite=True,
            allow_self_signup_access_code=True,
            allow_self_signup_open=True,
            allow_self_signup_email_domain=True,
            allow_self_signup_qr=True,
            allowed_email_domains=["example.test"],
            required_auth_factor_count=1,
            admin_required_auth_factor_count=1,
            signup_qr_expiry_days=90,
            access_code_single_use=False,
        )


@pytest.fixture(autouse=True)
def app_settings(settings, monkeypatch):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.ENV_TYPE = "production"
    settings.PROJECT_NAME = PROJECT
    settings.LANGUAGE_CODE = "de"
    settings.ALLOWED_HOSTS = ["app.example.test"]
    settings.TURNSTILE_SECRET_KEY = ""
    monkeypatch.setattr(
        "django_core_micha.invitations.mixins.has_invite_admin_rights",
        lambda user, request=None: user.is_superuser,
    )


@pytest.fixture
def profiles(monkeypatch):
    """The profiles of an app, by user id."""
    store = {}
    monkeypatch.setattr(User, "profile", property(lambda user: store.get(user.pk)), raising=False)
    return store


@pytest.fixture
def cached_profiles(monkeypatch):
    """Like ``profiles``, but a user instance keeps its first answer, "no profile"
    included, as a Django reverse one-to-one does."""
    store = {}

    def profile(user):
        if "_profile_answer" not in user.__dict__:
            user.__dict__["_profile_answer"] = store.get(user.pk)
        return user.__dict__["_profile_answer"]

    monkeypatch.setattr(User, "profile", property(profile), raising=False)
    return store


@pytest.fixture
def profile_signal(profiles):
    """The app creates the profile when the user is saved; returns its model default."""
    default = {"language": "en"}
    uid = "test-account-language-profile"

    def create_profile(sender, instance, created, **kwargs):
        if created:
            profiles[instance.pk] = Profile(default["language"])

    post_save.connect(create_profile, sender=User, weak=False, dispatch_uid=uid)
    yield default
    post_save.disconnect(sender=User, dispatch_uid=uid)


def _headers(accept_language):
    headers = {"HTTP_HOST": "app.example.test"}
    if accept_language is not None:
        headers["HTTP_ACCEPT_LANGUAGE"] = accept_language
    return headers


def _post(action, payload, *, accept_language=None, viewset=Users, user=None):
    request = APIRequestFactory().post("/users/", payload, format="json", **_headers(accept_language))
    if user is not None:
        force_authenticate(request, user=user)
    response = viewset.as_view({"post": action}, **getattr(viewset, action).kwargs)(request)
    response.render()
    return response


def _request_registration(email, *, accept_language, mode=SIGNUP_MODE_OPEN, extra=None, viewset=Users):
    response = _post(
        "register_request",
        {"email": email, "mode": mode, **(extra or {})},
        accept_language=accept_language,
        viewset=viewset,
    )
    assert response.status_code == 201, response.data
    message = mail.outbox[-1]
    return message, re.search(r"token=(\S+)", message.body).group(1)


def _confirm(token, *, accept_language="en-GB,en;q=0.9", viewset=Users):
    response = _post(
        "register_confirm",
        {"token": token, "password": PASSWORD},
        accept_language=accept_language,
        viewset=viewset,
    )
    assert response.status_code == 201, response.data


def _assert_registration_mail(message, language):
    subject = email_texts.PENDING_REGISTRATION_SUBJECT[language].format(project_name=PROJECT)
    assert message.subject == subject
    assert f'lang="{language}"' in message.alternatives[0][0]


def _invite(email, *, accept_language="en"):
    admin, _created = User.objects.get_or_create(
        username="admin@example.test",
        defaults={"email": "admin@example.test", "is_superuser": True},
    )
    response = _post("invite", {"email": email}, accept_language=accept_language, user=admin)
    assert response.status_code == 201, response.data
    return mail.outbox[-1]


def _assert_invite_mail(message, language):
    assert message.subject == email_texts.INVITE_SUBJECT[language].format(project_name=PROJECT)


def _accept(message, *, accept_language):
    uid, token = re.search(r"/invite/([^/\s]+)/([^/\s]+)/", message.body).groups()
    request = APIRequestFactory().post(
        "/invite/", {"new_password": PASSWORD}, format="json", **_headers(accept_language)
    )
    with patch.object(ScopedRateThrottle, "THROTTLE_RATES", {"password_reset": "1000/hour"}):
        response = PasswordResetConfirmView.as_view()(request, uidb64=uid, token=token)
    assert response.status_code == 200, response.data


def _language(email):
    return User.objects.get(email=email).profile.language


def test_french_registration_confirmed_in_another_language(profile_signal):
    message, token = _request_registration("new@example.test", accept_language="fr")
    _confirm(token, accept_language="de")

    _assert_registration_mail(message, "fr")
    assert _language("new@example.test") == "fr"


@pytest.mark.parametrize(
    "mode",
    [SIGNUP_MODE_OPEN, SIGNUP_MODE_ACCESS_CODE, SIGNUP_MODE_EMAIL_DOMAIN, SIGNUP_MODE_QR],
)
def test_every_way_of_registering_keeps_the_page_language(profile_signal, mode):
    extra = {}
    if mode == SIGNUP_MODE_ACCESS_CODE:
        extra["access_code"] = AccessCode.objects.create(code="join-us").code
    elif mode == SIGNUP_MODE_QR:
        extra["registration_context_token"] = create_signup_context_token(expires_minutes=60)[0]

    message, token = _request_registration(
        "new@example.test", accept_language="fr-CH,fr;q=0.9,en;q=0.8", mode=mode, extra=extra
    )
    _confirm(token)

    _assert_registration_mail(message, "fr")
    assert _language("new@example.test") == "fr"


@pytest.mark.parametrize("accept_language", [None, "", "it-IT", "*", "fr;q=0", "not a header!"])
def test_no_usable_language_gives_the_language_of_the_app(profile_signal, accept_language):
    profile_signal["language"] = "fr"  # an app's own default must not survive

    message, token = _request_registration("new@example.test", accept_language=accept_language)
    _confirm(token, accept_language="fr")

    assert "language" not in decode_pending_registration_token(token)
    _assert_registration_mail(message, "de")
    assert _language("new@example.test") == "de"


@pytest.mark.parametrize("language", [None, "it"])
def test_link_without_a_known_language_gives_the_language_of_the_app(profile_signal, language):
    """Without one: a link signed by the previous version."""
    token = create_pending_registration_token(
        email="old-link@example.test", mode=SIGNUP_MODE_OPEN, language=language
    )
    _confirm(token, accept_language="fr")

    assert _language("old-link@example.test") == "de"


def test_profile_created_by_a_registration_hook_gets_the_language(profiles):
    seen = []

    class HookUsers(Users):
        def apply_registration_context(self, user, registration_context):
            seen.append(user.profile)
            profiles[user.pk] = Profile("en")

    _message, token = _request_registration("new@example.test", accept_language="fr", viewset=HookUsers)
    _confirm(token, viewset=HookUsers)

    assert seen == [None]
    assert _language("new@example.test") == "fr"


def test_profile_hidden_by_an_earlier_lookup_gets_the_language(cached_profiles):
    seen = []

    class HookUsers(Users):
        def apply_registration_context(self, user, registration_context):
            cached_profiles[user.pk] = Profile("en")
            seen.append(user.profile)

    _message, token = _request_registration("new@example.test", accept_language="fr", viewset=HookUsers)
    _confirm(token, viewset=HookUsers)

    assert seen == [None]  # this instance still holds the earlier answer
    assert _language("new@example.test") == "fr"


def test_existing_profile_has_the_language_before_the_hooks_which_may_change_it(profile_signal):
    seen = []

    class HookUsers(Users):
        def apply_registration_context(self, user, registration_context):
            seen.append(user.profile.language)
            user.profile.language = "en"

    _message, token = _request_registration("new@example.test", accept_language="fr", viewset=HookUsers)
    _confirm(token, viewset=HookUsers)

    assert seen == ["fr"]
    assert _language("new@example.test") == "en"


def test_first_supported_language_of_the_page_is_taken(profile_signal):
    message, token = _request_registration("new@example.test", accept_language="it-CH,it;q=0.9,fr;q=0.8")
    _confirm(token)

    _assert_registration_mail(message, "fr")
    assert _language("new@example.test") == "fr"


def test_older_creation_path_gives_the_language_of_the_app(profile_signal):
    Users()._upsert_user_for_registration("older@example.test")

    assert _language("older@example.test") == "de"


def test_older_creation_path_keeps_the_language_of_an_existing_account(profile_signal):
    user = User.objects.create_user(username="older@example.test", email="older@example.test")
    user.profile.language = "fr"

    _user, created = Users()._upsert_user_for_registration("older@example.test")

    assert not created
    assert _language("older@example.test") == "fr"


@pytest.mark.parametrize("app_language", ["de", "en"])
def test_invitation_is_in_the_language_of_the_app(settings, profile_signal, app_language):
    settings.LANGUAGE_CODE = app_language
    profile_signal["language"] = "fr"

    message = _invite("guest@example.test", accept_language="fr")

    _assert_invite_mail(message, app_language)
    assert _language("guest@example.test") == app_language


def test_unsupported_app_language_gives_english(settings, profile_signal):
    settings.LANGUAGE_CODE = "it"
    profile_signal["language"] = "fr"

    message = _invite("guest@example.test")

    _assert_invite_mail(message, "en")
    assert _language("guest@example.test") == "en"


@pytest.mark.parametrize("accept_language, expected", [("fr", "fr"), (None, "de"), ("it", "de")])
def test_accepting_an_invitation_takes_the_language_of_the_page(profile_signal, accept_language, expected):
    """Without a usable one, that of the app."""
    message = _invite("guest@example.test")
    # As on an account invited by the previous version.
    User.objects.get(email="guest@example.test").profile.language = "en"

    _accept(message, accept_language=accept_language)

    assert _language("guest@example.test") == expected


def test_storing_the_language_saves_no_other_profile_field(profile_signal):
    message = _invite("guest@example.test")
    profile = User.objects.get(email="guest@example.test").profile
    profile.saves.clear()

    _accept(message, accept_language="fr")

    assert profile.saves == [["language"]]


def test_profile_created_when_an_invitation_is_accepted_gets_the_language(profiles):
    def create_profile(sender, user, **kwargs):
        profiles[user.pk] = Profile("en")

    message = _invite("guest@example.test")
    registration_completed.connect(create_profile, weak=False)
    try:
        _accept(message, accept_language="fr")
    finally:
        registration_completed.disconnect(create_profile)

    assert _language("guest@example.test") == "fr"


def test_profile_without_a_language_is_left_alone(profile_signal):
    profile_signal["language"] = None

    _message, token = _request_registration("new@example.test", accept_language="fr")
    _confirm(token)
    _accept(_invite("guest@example.test"), accept_language="fr")

    for email in ("new@example.test", "guest@example.test"):
        profile = User.objects.get(email=email).profile
        assert not hasattr(profile, "language")
        assert profile.saves == [None]  # only from marking the profile as invited


def test_repeated_invitation_and_new_password_keep_a_used_account(profiles, profile_signal):
    user = User.objects.create_user(username="used@example.test", email="used@example.test", password=PASSWORD)
    profiles[user.pk].language = "fr"

    message = _invite("used@example.test")
    _assert_invite_mail(message, "fr")
    assert _language("used@example.test") == "fr"

    _accept(message, accept_language="de")
    assert _language("used@example.test") == "fr"


def test_first_password_of_a_signed_in_account_keeps_its_language(profiles, profile_signal):
    """For instance an account that has only signed in through a social provider."""
    user = User.objects.create_user(username="social@example.test", email="social@example.test")
    User.objects.filter(pk=user.pk).update(password="!unusable", last_login=timezone.now())
    profiles[user.pk].language = "fr"

    _accept(_invite("social@example.test"), accept_language="de")

    assert _language("social@example.test") == "fr"


def test_users_without_a_profile_register_and_accept_as_before():
    message, token = _request_registration("new@example.test", accept_language="fr")
    _confirm(token)
    _assert_registration_mail(message, "fr")

    invitation = _invite("guest@example.test")
    _assert_invite_mail(invitation, "de")
    _accept(invitation, accept_language="fr")

    assert User.objects.get(email="guest@example.test").check_password(PASSWORD)
