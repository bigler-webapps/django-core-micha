import re
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core import mail

from django_core_micha.notifications import delivery
from django_core_micha.notifications.email_layout import render_email, resolve_presentation
from django_core_micha.notifications.mail_markup import luminance
from django_core_micha.notifications.mail_parts import MailItem, MailParts, format_due_date
from django_core_micha.notifications.message_mail import item_from
from django_core_micha.notifications.text_registry import _REGISTRY as TEXTS
from django_core_micha.notifications.types import NotificationType


@pytest.fixture(autouse=True)
def app_settings(settings):
    settings.PUBLIC_ORIGIN = "https://example.test"
    settings.NOTIFICATION_EMAIL_ACCENT = "#367964"
    settings.NOTIFICATION_EMAIL_LOGO_URL = "/logo.png"


def _parts(**overrides):
    values = dict(
        greeting="Hallo Alex",
        items=[
            MailItem("<b>Fee</b>", "Camp & more", "Fällig am 30. Juni 2027", "CHF 280", "/fee"),
            MailItem("Unsafe", url="javascript:alert(1)"),
        ],
        quote="First line\n<script>x</script>",
        quote_label="Message of the team",
        reason="You get reminders.",
        settings_url="/settings",
    )
    values.update(overrides)
    return MailParts(**values)


def test_list_quotation_and_footer_stand_in_both_parts():
    text, html = render_email("Title", "", None, "de", parts=_parts())

    for value in ("Camp", "CHF 280", "Message of the team", "First line", "You get reminders.",
                  "https://example.test/fee", "https://example.test/settings"):
        assert value in text and value in html
    assert "<b>Fee</b>" in text
    assert "&lt;b&gt;Fee&lt;/b&gt;" in html and "<b>Fee" not in html and "<script>" not in html
    assert "First line<br>&lt;script&gt;" in html
    assert "javascript:" not in text + html
    assert "E-Mails abschalten" in text and "E-Mails abschalten" in html


def test_head_colour_logo_and_preview_line():
    _, html = render_email("Title", "", None, "de", parts=_parts())

    assert 'bgcolor="#367964"' in html
    assert 'src="https://example.test/logo.png"' in html
    assert html.count("<img") == 1 and "@import" not in html and "url(" not in html
    assert 'overflow:hidden;">Fällig am 30. Juni 2027, CHF 280</div>' in html


@pytest.mark.parametrize("logo", ["", "http://cdn.test/logo.png", "//cdn.test/logo.png", "logo.png", 7])
def test_unusable_logo_or_colour_never_stops_a_mail(settings, logo):
    settings.NOTIFICATION_EMAIL_LOGO_URL = logo
    settings.NOTIFICATION_EMAIL_ACCENT = "red"

    _, html = render_email("Title", "Body", None, "de")

    assert "<img" not in html
    assert 'bgcolor="#3D5A99"' in html


def test_a_pale_accent_colour_falls_back_to_the_default(settings):
    settings.NOTIFICATION_EMAIL_ACCENT = "#FFEE88"

    _, html = render_email("Title", "Body", None, "de")

    assert 'bgcolor="#3D5A99"' in html and "#FFEE88" not in html


@pytest.mark.parametrize("accent", ["#367964", "#000000", "#3D5A99"])
def test_the_colour_on_the_dark_card_reaches_its_contrast(settings, accent):
    settings.NOTIFICATION_EMAIL_ACCENT = accent

    _, html = render_email("Title", "Body", None, "de")

    colour = re.search(r"\.act\{color:(#[0-9A-F]{6})!important\}", html).group(1)
    card = re.search(r"\.card\{background:(#[0-9A-F]{6})!important", html).group(1)
    assert (luminance(colour) + .05) / (luminance(card) + .05) >= 6.5


def test_a_due_time_is_written_in_the_todo_timezone(settings):
    settings.TODO_ENGINE_TIMEZONE = "Europe/Zurich"

    assert format_due_date("2027-06-30T22:30:00+00:00", "de") == "Fällig am 1. Juli 2027 um 00:30 Uhr"


def test_a_literal_title_template_names_an_item_without_other_names():
    assert item_from({"title_key": "Fee {amount}"}, "de", {"amount": "CHF 5"}).name == "Fee CHF 5"


def test_bad_news_has_a_dark_red_head():
    _, html = render_email("Title", "Body", None, "de", parts=_parts(bad_news=True))

    assert 'class="pad band bad" bgcolor="#8E2A22"' in html


def test_a_declared_fact_is_struck_through(monkeypatch):
    for key in ("impact", "label", "value"):
        monkeypatch.setitem(TEXTS, key, {"de": f"text-{key}"})
    policy = NotificationType(
        key="moved", category="system", mode="event", resolution="user-done", active=True,
        email_impact_key="impact", email_fact_keys=(("label", "value"),), email_struck_label_keys=("label",),
    )

    text, html = render_email("Title", "Body", None, "de", resolve_presentation(policy, "de", {}))

    assert ">text-value</s>" in html
    assert "text-label: text-value (nicht mehr gültig)" in text


@pytest.mark.django_db
def test_subject_names_the_first_item_in_the_recipients_language(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    mail.outbox = []
    user = get_user_model().objects.create_user(username="list", email="list@example.test")
    user.profile = SimpleNamespace(language="fr")

    delivery._send_email(
        title="Heading", body="Body", url=None, users=[user], bypass_preference_check=True,
        parts=MailParts(items=[MailItem("A"), MailItem("B"), MailItem("C")]),
    )

    assert mail.outbox[0].subject == "A et 2 autres messages"
    assert ">Heading</td>" in mail.outbox[0].alternatives[0][0]
