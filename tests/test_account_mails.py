import re
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core import mail

from django_core_micha.auth.services import send_recovery_link_to_user
from django_core_micha.emails.account_mail_html import render_account_mail_html
from django_core_micha.invitations.emails import send_invite_or_reset_email, send_pending_registration_email

URL = "https://app.example.test/link/uid/token/"
KINDS = ("registration", "invite", "reset", "recovery")
INFORMAL = {"de": r"\b(du|dein\w*)\b", "fr": r"\b(tu|ton|ta)\b"}
FORMAL = {"de": r"\b(Sie|Ihr\w*)\b", "fr": r"\b(vous|votre|vos)\b"}


@pytest.fixture(autouse=True)
def mail_settings(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.ENV_TYPE = "production"
    settings.PROJECT_NAME = "Example App"
    settings.DEFAULT_FROM_EMAIL = "default@example.test"
    settings.INVITATIONS_FROM_EMAIL = "team@example.test"
    settings.INVITATIONS_REPLY_TO = "reply@example.test"
    mail.outbox = []


def _user(language):
    user = get_user_model().objects.create_user(
        username=f"account-{language}", email=f"{language}@example.test", first_name="<Alex>",
    )
    user.profile = SimpleNamespace(language=language)
    return user


def _send(kind, user):
    if kind == "registration":
        send_pending_registration_email(email=user.email, url=URL)
    elif kind == "recovery":
        send_recovery_link_to_user(SimpleNamespace(user=user), URL)
    else:
        send_invite_or_reset_email(user=user, url=URL, is_new_user=kind == "invite")
    return mail.outbox[-1] if mail.outbox else None


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["de", "fr", "en"])
@pytest.mark.parametrize("kind", KINDS)
def test_account_mail_has_both_parts_with_the_link(settings, kind, language):
    settings.LANGUAGE_CODE = language
    message = _send(kind, _user(language))
    text, (html, mimetype) = message.body, message.alternatives[0]

    assert mimetype == "text/html"
    assert f"\n{URL}\n" in text
    assert f'href="{URL}"' in html and html.count("<a ") == 1
    assert "Example App" in message.subject
    assert message.to == [f"{language}@example.test"]
    if kind == "recovery":
        assert message.from_email == "default@example.test"
    else:
        assert message.from_email == "team@example.test"
        assert message.extra_headers["Reply-To"] == "reply@example.test"
    if kind != "registration":
        assert "<Alex>" in text
        assert "&lt;Alex&gt;" in html and "<Alex>" not in html
    if language in INFORMAL:
        for part in (text, html):
            assert re.search(INFORMAL[language], part)
            assert not re.search(FORMAL[language], part)


@pytest.mark.django_db
@pytest.mark.parametrize("language, unit", [("de", "Tage"), ("fr", "jours"), ("en", "days")])
@pytest.mark.parametrize("override", [None, 7])
def test_invite_mail_names_how_many_days_the_link_is_valid(settings, language, unit, override):
    if override is not None:
        settings.INVITE_LINK_TIMEOUT_DAYS = override

    message = _send("invite", _user(language))

    for part in (message.body, message.alternatives[0][0]):
        assert f"{override or 30} {unit}" in part


@pytest.mark.django_db
@pytest.mark.parametrize("kind", KINDS)
def test_local_instance_sends_nothing(settings, kind):
    settings.ENV_TYPE = "local"

    assert _send(kind, _user("de")) is None


@pytest.mark.django_db
def test_mail_goes_out_as_text_when_the_layout_fails(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("layout")

    monkeypatch.setattr("django_core_micha.notifications.email_layout.render_email", broken)

    message = _send("reset", _user("de"))

    assert URL in message.body and not getattr(message, "alternatives", [])


def test_link_stands_as_text_when_no_button_can_be_drawn():
    html = render_account_mail_html("registration", url="javascript:alert(1)", language="de")

    assert "javascript:alert(1)" in html and "href=" not in html
