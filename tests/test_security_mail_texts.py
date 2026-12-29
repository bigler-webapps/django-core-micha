import re
from datetime import datetime, timezone
from html import escape
from types import SimpleNamespace

import pytest
from allauth.core import context as allauth_context
from django.core import mail
from django.test import RequestFactory

from django_core_micha.auth.adapters import CoreAccountAdapter, CoreMFAAdapter
from django_core_micha.emails import security_mail
from django_core_micha.notifications import email_layout

IP = "198.51.100.7"
BROWSER = "Mozilla/5.0 (X11; Linux x86_64) SecretBrowser/9.9"
ACCENT = "#1E7A4C"
PROVIDER = SimpleNamespace(name="Google")
MOMENT = datetime(2026, 12, 29, 13, 5, tzinfo=timezone.utc)
INFORMAL = {"de": r"\b(du|dein\w*)\b", "fr": r"\b(tu|ton|ta)\b"}
FORMAL = {"de": r"\b(Sie|Ihr\w*)\b", "fr": r"\b(vous|votre|vos)\b"}

NOTICES = {
    "account/email/password_changed": {},
    "account/email/password_set": {},
    "account/email/password_reset": {},
    "account/email/email_changed": {"from_email": "old@mail.test", "to_email": "new@mail.test"},
    "account/email/email_deleted": {"deleted_email": "gone@mail.test"},
    "socialaccount/email/account_connected": {"provider": PROVIDER},
    "socialaccount/email/account_disconnected": {"provider": PROVIDER},
    "mfa/email/totp_activated": {},
    "mfa/email/totp_deactivated": {},
    "mfa/email/webauthn_added": {},
    "mfa/email/webauthn_removed": {},
    "mfa/email/recovery_codes_generated": {},
}


@pytest.fixture(autouse=True)
def app(settings):
    # The site record of the app still says example.com: the host of the request.
    settings.PROJECT_NAME = "Example App"
    settings.NOTIFICATION_EMAIL_ACCENT = ACCENT
    settings.TIME_ZONE = "Europe/Zurich"
    settings.ALLOWED_HOSTS = ["example.com"]
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.ACCOUNT_EMAIL_NOTIFICATIONS = True
    settings.TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}]
    mail.outbox = []


def request_for(accept_language="en"):
    return RequestFactory().post(
        "/", REMOTE_ADDR=IP, SERVER_NAME="example.com",
        HTTP_USER_AGENT=BROWSER, HTTP_ACCEPT_LANGUAGE=accept_language,
    )


def send(prefix, language="en", values=None, *, accept_language="en", timestamp=MOMENT):
    user = SimpleNamespace(profile=SimpleNamespace(language=language))
    request = request_for(accept_language)
    with allauth_context.request_context(request):
        CoreAccountAdapter(request).send_notification_mail(
            prefix, user, {"timestamp": timestamp, **(values or {})}, email="me@mail.test"
        )
    assert len(mail.outbox) == 1
    return mail.outbox[0]


def parts(message):
    (html, mimetype), = message.alternatives
    assert mimetype == "text/html"
    return message.subject, message.body, html


@pytest.mark.parametrize("language", ["de", "fr", "en"])
@pytest.mark.parametrize("prefix", list(NOTICES))
def test_notice_is_in_the_look_of_the_app_without_traces_of_the_request(prefix, language):
    subject, text, html = parts(send(prefix, language, NOTICES[prefix]))

    for part in (subject, text, html):
        assert "Example App" in part
        assert "example.com" not in part
        assert IP not in part and "SecretBrowser" not in part
    assert "[" not in subject
    assert "http" not in text and "href" not in html
    assert ACCENT.lower() in html.lower()
    if language in INFORMAL:
        for part in (text, html):
            assert re.search(INFORMAL[language], part, re.I)
            assert not re.search(FORMAL[language], part)


@pytest.mark.parametrize("language, moment, provider_text", [
    ("de", "29. Dezember 2026 um 14:05 Uhr", "Dein Konto bei Example App ist nicht mehr mit Google verbunden."),
    ("fr", "29 décembre 2026 à 14:05", "Ton compte chez Example App n'est plus connecté à Google."),
    ("en", "29 December 2026 at 14:05", "Your account at Example App is no longer connected to Google."),
])
def test_notice_names_provider_and_local_time(language, moment, provider_text):
    message = send("socialaccount/email/account_disconnected", language, {"provider": PROVIDER})
    subject, text, html = parts(message)

    assert provider_text in text and escape(provider_text) in html
    assert "Google" in subject
    for part in (text, html):
        assert escape(moment) in part
        assert "13:05" not in part


def test_changed_and_removed_addresses_are_shown_and_escaped():
    odd = 'a<b>&"c"@mail.test'
    _, text, html = parts(send("account/email/email_changed", "de", {"from_email": "old@mail.test", "to_email": odd}))
    assert "Bisher: old@mail.test" in text and f"Neu: {odd}" in text
    assert "old@mail.test" in html and escape(odd) in html and odd not in html
    assert "Warst du das nicht? Melde dich sofort beim Support von Example App." in text
    assert "Passwort" not in text.split("Wann")[1]
    mail.outbox.clear()

    _, text, html = parts(send("account/email/email_deleted", "de", {"deleted_email": odd}))
    assert f"Entfernt: {odd}" in text and escape(odd) in html and odd not in html


def test_provider_name_is_escaped():
    provider = SimpleNamespace(name="<i>Prov</i>")
    _, text, html = parts(send("socialaccount/email/account_connected", "en", {"provider": provider}))
    assert "<i>Prov</i>" in text and "<i>" not in html and escape("<i>Prov</i>") in html


def test_language_is_that_of_the_account_not_of_the_request():
    subject, _, _ = parts(send("account/email/password_changed", "fr", accept_language="de"))
    assert subject == "Ton mot de passe a été modifié – Example App"
    mail.outbox.clear()

    subject, _, _ = parts(send("account/email/password_changed", "it", accept_language="de"))
    assert subject == "Your password was changed – Example App"


def test_unknown_notice_goes_out_with_the_library_text_and_the_app_name(settings, monkeypatch):
    settings.PUBLIC_ORIGIN = "https://app.mail.test"
    monkeypatch.delitem(security_mail.NOTICE_TEXTS, "account/email/password_changed")
    message = send("account/email/password_changed")

    assert message.subject == "[Example App] Password Changed"
    assert not message.alternatives
    assert "Hello from Example App!" in message.body and "Thank you for using Example App!" in message.body
    assert "app.mail.test" in message.body and "example.com" not in message.body


def test_unknown_notice_without_public_origin_names_the_app_instead_of_example_com(settings, monkeypatch):
    settings.PUBLIC_ORIGIN = None
    monkeypatch.delitem(security_mail.NOTICE_TEXTS, "account/email/password_changed")
    message = send("account/email/password_changed")

    assert "example.com" not in message.body
    assert "Thank you for using Example App!" in message.body


def test_explicit_subject_prefix_wins_for_a_mail_with_the_library_text(settings, monkeypatch):
    settings.ACCOUNT_EMAIL_SUBJECT_PREFIX = "[Custom] "
    monkeypatch.delitem(security_mail.NOTICE_TEXTS, "account/email/password_changed")
    message = send("account/email/password_changed")

    assert message.subject == "[Custom] Password Changed"


ADDRESS_ADVICE = {
    "de": "Warst du das nicht? Melde dich sofort beim Support von Example App.",
    "fr": "Ce n'était pas toi ? Contacte tout de suite le support de Example App.",
    "en": "Was this not you? Contact the support of Example App right away.",
}
PASSWORD_ADVICE = {
    "de": "Warst du das nicht? Setze auf der Anmeldeseite sofort ein neues Passwort und melde dich beim Support von Example App.",
    "fr": "Ce n'était pas toi ? Définis tout de suite un nouveau mot de passe sur la page de connexion et contacte le support de Example App.",
    "en": "Was this not you? Set a new password on the sign-in page right away and contact the support of Example App.",
}


@pytest.mark.parametrize("language", ["de", "fr", "en"])
def test_deleted_address_advises_the_support_without_password_advice(language):
    _, text, html = parts(send("account/email/email_deleted", language, NOTICES["account/email/email_deleted"]))

    assert ADDRESS_ADVICE[language] in text and escape(ADDRESS_ADVICE[language]) in html
    assert PASSWORD_ADVICE[language] not in text and escape(PASSWORD_ADVICE[language]) not in html


@pytest.mark.parametrize("language", ["de", "fr", "en"])
@pytest.mark.parametrize("prefix", [p for p in NOTICES if not p.startswith("account/email/email_")])
def test_other_notices_advise_a_new_password_and_the_support(prefix, language):
    _, text, html = parts(send(prefix, language, NOTICES[prefix]))

    assert PASSWORD_ADVICE[language] in text and escape(PASSWORD_ADVICE[language]) in html
    assert ADDRESS_ADVICE[language] not in text


def test_text_mail_goes_out_when_the_layout_fails(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("no layout")

    monkeypatch.setattr(email_layout, "render_email", broken)
    message = send("account/email/password_changed", "de")
    assert not message.alternatives
    assert "Das Passwort deines Kontos bei Example App wurde geändert." in message.body


@pytest.mark.parametrize("public_origin, rp_id", [("https://app.mail.test", "app.mail.test"), (None, "example.com")])
def test_passkey_name_and_authenticator_issuer_are_the_app_name(settings, public_origin, rp_id):
    settings.PUBLIC_ORIGIN = public_origin
    request = request_for()
    with allauth_context.request_context(request):
        adapter = CoreMFAAdapter(request)
        entity = adapter.get_public_key_credential_rp_entity()
        issuer = adapter.get_totp_issuer()

    assert entity == {"id": rp_id, "name": "Example App"}
    assert issuer == "Example App"
