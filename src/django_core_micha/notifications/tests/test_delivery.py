import json
import re

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.notifications import delivery
from django_core_micha.notifications.models import NotificationPreference, PushSubscription
from django_core_micha.notifications.views import NotificationInboxView, PushSubscriptionView


@pytest.mark.django_db
def test_send_push_sends_each_active_subscription(settings, monkeypatch):
    settings.VAPID_PRIVATE_KEY = "private"
    settings.VAPID_CLAIM_EMAIL = "push@example.test"
    user = get_user_model().objects.create_user(username="push", email="push@example.test", password="password")
    NotificationPreference.objects.create(user=user, push_opt_in=True)
    first = PushSubscription.objects.create(user=user, endpoint="https://push.test/one", p256dh="one", auth="one")
    second = PushSubscription.objects.create(user=user, endpoint="https://push.test/two", p256dh="two", auth="two")
    sent = []
    monkeypatch.setattr(delivery, "webpush", lambda **kwargs: sent.append(kwargs))

    delivery._send_push(title="Title", body="Body", url="/next", users=[user])

    assert {call["subscription_info"]["endpoint"] for call in sent} == {first.endpoint, second.endpoint}
    assert json.loads(sent[0]["data"]) == {"title": "Title", "body": "Body", "url": "/next"}


@pytest.mark.django_db
def test_send_push_deletes_gone_subscription(settings, monkeypatch):
    settings.VAPID_PRIVATE_KEY = "private"
    user = get_user_model().objects.create_user(username="gone", email="gone@example.test", password="password")
    NotificationPreference.objects.create(user=user, push_opt_in=True)
    subscription = PushSubscription.objects.create(user=user, endpoint="https://push.test/gone", p256dh="key", auth="auth")

    class Gone(Exception):
        response = type("Response", (), {"status_code": 410})()

    monkeypatch.setattr(delivery, "WebPushException", Gone)
    monkeypatch.setattr(delivery, "webpush", lambda **kwargs: (_ for _ in ()).throw(Gone()))
    delivery._send_push(title="Title", body="Body", url="/next", users=[user])

    assert not PushSubscription.objects.filter(pk=subscription.pk).exists()


@pytest.mark.django_db
def test_send_email_filters_opt_in_and_isolates_failures(monkeypatch):
    user_model = get_user_model()
    failing = user_model.objects.create_user(username="failing", email="failing@example.test", password="password")
    succeeding = user_model.objects.create_user(username="succeeding", email="succeeding@example.test", password="password")
    opted_out = user_model.objects.create_user(username="out", email="out@example.test", password="password")
    NotificationPreference.objects.create(user=failing, email_opt_in=True)
    NotificationPreference.objects.create(user=succeeding, email_opt_in=True)
    NotificationPreference.objects.create(user=opted_out, email_opt_in=False)
    sent_to = []

    class Message:
        def __init__(self, **kwargs):
            self.to = kwargs["to"]

        def attach_alternative(self, *args):
            return None

        def send(self, fail_silently=False):
            if self.to == [failing.email]:
                raise RuntimeError("SMTP failure")
            sent_to.extend(self.to)

    monkeypatch.setattr(delivery, "EmailMultiAlternatives", Message)
    delivery._send_email(title="Title", body="Body", url="/next", users=[failing, succeeding, opted_out])

    assert sent_to == [succeeding.email]


@pytest.mark.django_db
def test_send_email_bypass_preference_check_ignores_opt_out(monkeypatch):
    user_model = get_user_model()
    opted_out = user_model.objects.create_user(username="forced", email="forced@example.test", password="password")
    NotificationPreference.objects.create(user=opted_out, email_opt_in=False)
    sent_to = []

    class Message:
        def __init__(self, **kwargs):
            self.to = kwargs["to"]

        def attach_alternative(self, *args):
            return None

        def send(self, fail_silently=False):
            sent_to.extend(self.to)

    monkeypatch.setattr(delivery, "EmailMultiAlternatives", Message)
    delivery._send_email(
        title="Title", body="Body", url="/next", users=[opted_out], bypass_preference_check=True
    )

    assert sent_to == [opted_out.email]


@pytest.mark.django_db
def test_send_push_bypass_preference_check_ignores_opt_out(settings, monkeypatch):
    settings.VAPID_PRIVATE_KEY = "private"
    user = get_user_model().objects.create_user(username="forced-push", email="forced-push@example.test", password="password")
    NotificationPreference.objects.create(user=user, push_opt_in=False)
    subscription = PushSubscription.objects.create(user=user, endpoint="https://push.test/forced", p256dh="key", auth="auth")
    sent = []
    monkeypatch.setattr(delivery, "webpush", lambda **kwargs: sent.append(kwargs))

    delivery._send_push(title="Title", body="Body", url="/next", users=[user], bypass_preference_check=True)

    assert {call["subscription_info"]["endpoint"] for call in sent} == {subscription.endpoint}


def test_push_to_users_targets_only_each_users_group(monkeypatch):
    recorded = []

    class Layer:
        async def group_send(self, group, event):
            recorded.append((group, event))

    layer = Layer()
    monkeypatch.setattr("channels.layers.get_channel_layer", lambda: layer)
    monkeypatch.setattr("asgiref.sync.async_to_sync", lambda fn: lambda *args, **kwargs: recorded.append((args[0], args[1])))
    users = [type("User", (), {"id": 1})(), type("User", (), {"id": 2})()]

    delivery.push_to_users(users, {"kind": "update"})

    assert recorded == [
        ("notifications_user_1", {"type": "message", "payload": {"kind": "update"}}),
        ("notifications_user_2", {"type": "message", "payload": {"kind": "update"}}),
    ]


def test_push_to_users_logs_delivery_failures_at_error_with_frame_type(monkeypatch, caplog):
    class Layer:
        async def group_send(self, group, event):
            raise RuntimeError("unavailable")

    layer = Layer()
    monkeypatch.setattr("channels.layers.get_channel_layer", lambda: layer)
    monkeypatch.setattr(
        "asgiref.sync.async_to_sync",
        lambda fn: lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("unavailable")),
    )

    delivery.push_to_users([type("User", (), {"id": 1})()], {"type": "message", "created_at": "now"})

    assert "WebSocket notification failed" in caplog.text
    assert "message" in caplog.text
    assert "ERROR" in caplog.text


def test_push_to_users_logs_encoding_failure_and_sends_to_no_one(monkeypatch, caplog):
    """The pre-loop JSON-safe round-trip (MSG-8) has its own failure path, distinct
    from a per-user group_send failure -- a payload that cannot be encoded is
    loop-invariant, so the correct behaviour is one error log and zero group_send
    calls, not one failure per recipient."""
    recorded = []

    class Layer:
        async def group_send(self, group, event):
            recorded.append((group, event))

    monkeypatch.setattr("channels.layers.get_channel_layer", lambda: Layer())
    monkeypatch.setattr("asgiref.sync.async_to_sync", lambda fn: lambda *args, **kwargs: recorded.append((args[0], args[1])))

    class ExplodingRenderer:
        def render(self, payload):
            raise TypeError("Object of type object is not JSON serializable")

    monkeypatch.setattr(delivery, "JSONRenderer", ExplodingRenderer)
    users = [type("User", (), {"id": 1})(), type("User", (), {"id": 2})()]

    delivery.push_to_users(users, {"type": "message", "unserializable": object()})

    assert recorded == []
    assert "ERROR" in caplog.text
    assert "encoding failed" in caplog.text
    assert "message" in caplog.text


def test_notification_envelope_is_additive_and_does_not_mutate_input():
    payload = {"type": "notification.status", "notification_id": 1}

    wrapped = delivery.notification_envelope(payload)

    assert wrapped == {"type": "notification.status", "notification_id": 1, "envelope": "notification"}
    assert payload == {"type": "notification.status", "notification_id": 1}


@pytest.mark.django_db
def test_push_subscription_cannot_be_claimed_by_another_user():
    user_model = get_user_model()
    owner = user_model.objects.create_user(username="owner", email="owner@example.test", password="password")
    other = user_model.objects.create_user(username="other", email="other@example.test", password="password")
    PushSubscription.objects.create(user=owner, endpoint="https://fcm.googleapis.com/owned", p256dh="key", auth="auth")
    request = APIRequestFactory().post(
        "/notifications/preferences/push-subscription/",
        {"subscription": {"endpoint": "https://fcm.googleapis.com/owned", "keys": {"p256dh": "new", "auth": "new"}}},
        format="json",
    )
    force_authenticate(request, user=other)

    response = PushSubscriptionView.as_view()(request)

    assert response.status_code == 409
    assert PushSubscription.objects.get(endpoint="https://fcm.googleapis.com/owned").user_id == owner.id


@pytest.mark.django_db
def test_push_subscription_rejects_invalid_endpoint_without_creating_row():
    user = get_user_model().objects.create_user(username="ssrf", email="ssrf@example.test", password="password")
    request = APIRequestFactory().post(
        "/notifications/preferences/push-subscription/",
        {
            "subscription": {
                "endpoint": "https://169.254.169.254/latest/meta-data/",
                "keys": {"p256dh": "key", "auth": "auth"},
            }
        },
        format="json",
    )
    force_authenticate(request, user=user)
    initial_count = PushSubscription.objects.count()

    response = PushSubscriptionView.as_view()(request)

    assert response.status_code == 400
    assert PushSubscription.objects.count() == initial_count


def test_optional_inbox_returns_501_when_notification_model_is_unset(settings):
    settings.NOTIFICATION_MODEL = ""
    request = APIRequestFactory().get("/notifications/inbox/")
    force_authenticate(request, user=type("User", (), {"is_authenticated": True})())

    response = NotificationInboxView.as_view()(request)

    assert response.status_code == 501


@pytest.mark.parametrize("url", ["javascript:alert(1)", "//evil.test/path", "https://evil.test:bad/", "/bad path", "https://user:pass@example.test/"])
def test_email_omits_unsafe_action(settings, url):
    from django_core_micha.notifications.email_layout import render_email

    settings.PUBLIC_ORIGIN = "https://example.test"
    text, html = render_email("Title", "line one\nline two", url, "de")
    assert "href=" not in html
    assert "line one<br>line two" in html
    assert text.count("line one\nline two") == 1
    assert url not in text


@pytest.mark.django_db
@pytest.mark.parametrize("url", ["javascript:alert(1)", "//evil.test/path", "https://evil.test:bad/", "/bad path", "https://user:pass@example.test/"])
def test_send_email_omits_unsafe_destination_from_both_parts(settings, url):
    from django.core import mail

    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.PUBLIC_ORIGIN = "https://example.test"
    user = get_user_model().objects.create_user(username="unsafe-url", email="unsafe-url@example.test", password="password")
    mail.outbox.clear()

    delivery._send_email(title="Legacy", body="line one\nline two", url=url, users=[user], bypass_preference_check=True)

    message = mail.outbox[-1]
    assert message.body == "line one\nline two"
    assert "href=" not in message.alternatives[0].content
    assert "user:pass" not in message.body and "evil.test" not in message.body


@pytest.mark.django_db
def test_send_email_keeps_legacy_plain_text_for_valid_destination(settings):
    from django.core import mail

    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.PUBLIC_ORIGIN = "https://example.test"
    user = get_user_model().objects.create_user(username="valid-url", email="valid-url@example.test", password="password")
    mail.outbox.clear()

    delivery._send_email(title="Legacy", body="First\nSecond", url="/path?q=1#x", users=[user], bypass_preference_check=True)

    assert mail.outbox[-1].body == "First\nSecond\n\nhttps://example.test/path?q=1#x"


def test_email_structured_rendering_and_optional_fixtures(settings, monkeypatch):
    import os
    from pathlib import Path
    from django_core_micha.notifications import email_layout

    settings.PUBLIC_ORIGIN = "https://example.test"
    settings.NOTIFICATION_EMAIL_ACCENT = "#ffffff"
    monkeypatch.setattr(email_layout, "get_project_name", lambda: "Project & Co")
    presentation = ("Impact <urgent>", [("Who", "A & B"), ("When", "Now")], "Detail last")
    text, html = email_layout.render_email("Title <1>", "Legacy", "/go?q=1&b=2#part", "en", presentation)
    assert text == "Project & Co\n\nTitle <1>\n\nImpact <urgent>\n\nWho: A & B\n\nWhen: Now\n\nOpen in Project & Co: https://example.test/go?q=1&b=2#part\n\nDetail last"
    assert "Impact &lt;urgent&gt;" in html and "A &amp; B" in html
    assert 'href="https://example.test/go?q=1&amp;b=2#part"' in html
    assert html.count("<a ") == 1 and "#3D5A99" in html and "prefers-color-scheme:dark" in html
    # The default accent, lightened until it reads well on the dark card.
    assert ".btn{background:#98A9CD!important}" in html and ".act{color:#98A9CD!important}" in html
    assert html.index("Who") < html.index("When") < html.index("<a ") < html.index("Detail last")
    settings.NOTIFICATION_EMAIL_ACCENT = "#123456"
    _, digest = email_layout.render_email("Digest", "Body", "https://example.test/x?q=1#f", "en", ("Summary", [("Tasks", "2")], None))
    assert "#123456" in digest and 'href="https://example.test/x?q=1#f"' in digest


@pytest.mark.django_db
def test_export_multipart_visual_fixtures(settings, monkeypatch):
    import os
    from pathlib import Path
    from types import SimpleNamespace
    from django.core import mail
    from django_core_micha.notifications import dispatch, email_layout
    from django_core_micha.notifications.text_registry import _REGISTRY as texts
    from django_core_micha.notifications.types import NotificationType, _REGISTRY as types

    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    user = get_user_model().objects.create_user(username="visual", email="visual@example.test")
    user.profile = SimpleNamespace(language="en")
    recipient = SimpleNamespace(user=user)
    entries = {"impact": "Three pending test releases on ops-demo are affected by the outage.",
               "start": "Start", "start-value": "14 December 2026 10:00 to 10:42 Europe/Zurich",
               "duration": "Duration", "duration-value": "42 minutes",
               "unit": "Affected unit", "unit-value": "3 pending test releases",
               "detail": "Reason: scheduled maintenance."}
    for key, value in entries.items():
        monkeypatch.setitem(texts, key, {"en": value})
    monkeypatch.setitem(types, "visual-incident", NotificationType(
        key="visual-incident", category="system", mode="event", resolution="user-done", active=True,
        email_impact_key="impact", email_fact_keys=(("start", "start-value"), ("duration", "duration-value"), ("unit", "unit-value")), email_detail_key="detail"))
    mail.get_connection()
    monkeypatch.setattr(email_layout, "get_project_name", lambda: "Cockpit")
    notification = SimpleNamespace(notification_type="visual-incident", content={"title_key": "Outage on ops-demo", "body_key": "Legacy outage", "link": "https://cockpit.example.test/cockpit/status/activity"})
    dispatch.EmailDispatcher().deliver(notification, recipient)
    incident = mail.outbox[-1]
    assert incident.body.index("Start:") < incident.body.index("Duration:") < incident.body.index("Affected unit:")
    assert incident.alternatives[0][0].count("<a ") == 1
    monkeypatch.setattr(email_layout, "get_project_name", lambda: "Atlas")
    notification = SimpleNamespace(notification_type="visual-digest-unmapped", content={"title_key": "Todo reminders", "body_key": "Review release\nCheck deployment"})
    dispatch.EmailDispatcher().deliver(notification, recipient)
    digest = mail.outbox[-1]
    assert digest.body == "Review release\nCheck deployment"
    assert "<a " not in digest.alternatives[0][0]
    render_dir = os.environ.get("DCM_NOTIF_RENDER_DIR")
    if render_dir:
        for name, message in (("incident", incident), ("digest", digest)):
            Path(render_dir, f"{name}.html").write_text(message.alternatives[0][0], encoding="utf-8")
            Path(render_dir, f"{name}.txt").write_text(message.body, encoding="utf-8")


def test_incomplete_email_mapping_falls_back_to_legacy_body(monkeypatch):
    from django_core_micha.notifications.email_layout import render_email, resolve_presentation
    from django_core_micha.notifications.text_registry import _REGISTRY
    from django_core_micha.notifications.types import NotificationType

    monkeypatch.setitem(_REGISTRY, "impact-test", {"en": "Hello {missing}"})
    policy = NotificationType(key="test", category="system", mode="event", resolution="user-done", active=True, email_impact_key="impact-test")
    assert resolve_presentation(policy, "en", {}) is None
    text, html = render_email("Title", "Complete\nlegacy body", "", "en", None)
    assert text.count("Complete\nlegacy body") == 1
    assert html.count("Complete<br>legacy body") == 1
    assert "href=" not in html


@pytest.mark.parametrize("field", ["label", "value", "detail"])
@pytest.mark.parametrize("failure", ["missing-key", "missing-param"])
def test_incomplete_fact_or_detail_falls_back_wholly(monkeypatch, field, failure):
    from django_core_micha.notifications.email_layout import render_email, resolve_presentation
    from django_core_micha.notifications.text_registry import _REGISTRY
    from django_core_micha.notifications.types import NotificationType

    for key in ("impact", "label", "value", "detail"):
        monkeypatch.setitem(_REGISTRY, key, {"en": f"structured-{key}"})
    if failure == "missing-key":
        monkeypatch.delitem(_REGISTRY, field)
    else:
        monkeypatch.setitem(_REGISTRY, field, {"en": "broken {missing}"})
    policy = NotificationType(key="fallback", category="system", mode="event", resolution="user-done", active=True,
                              email_impact_key="impact", email_fact_keys=(("label", "value"),), email_detail_key="detail")
    presentation = resolve_presentation(policy, "en", {})
    assert presentation is None
    text, html = render_email("Title", "Complete\nlegacy body", "", "en", presentation)
    assert text.count("Complete\nlegacy body") == 1
    assert html.count("Complete<br>legacy body") == 1
    assert all(part not in text + html for part in ("structured-", "{missing}"))


@pytest.mark.django_db
@pytest.mark.parametrize("situation", ("one", "two", "three", "incomplete"))
def test_email_variant_multipart_for_two_languages(settings, monkeypatch, situation):
    from types import SimpleNamespace
    from django.core import mail
    from django_core_micha.notifications import dispatch
    from django_core_micha.notifications.text_registry import _REGISTRY as texts
    from django_core_micha.notifications.types import NotificationType, _REGISTRY as types

    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    variants = {}
    for name in ("one", "two", "three", "incomplete"):
        variants[name] = {"impact_key": f"{name}-impact", "fact_keys": ((f"{name}-label1", f"{name}-value1"), (f"{name}-label2", f"{name}-value2")), "detail_key": f"{name}-detail"}
        for part in ("impact", "label1", "value1", "label2", "value2", "detail"):
            if name == "incomplete" and part == "value2":
                continue
            monkeypatch.setitem(texts, f"{name}-{part}", {lang: f"Rendered {name} {part} {lang} {{job}} {{host}}" for lang in ("en", "fr")})
    monkeypatch.setitem(texts, "default-impact", {"en": "Default impact", "fr": "Default impact"})
    monkeypatch.setitem(types, "variant-multipart", NotificationType(key="variant-multipart", category="system", mode="event", resolution="user-done", active=True, email_impact_key="default-impact", email_variants=variants))
    monkeypatch.setitem(texts, situation, {lang: f"Legacy {situation} {lang}" for lang in ("en", "fr")})
    mail.get_connection()
    for lang in ("en", "fr"):
        user = get_user_model().objects.create_user(username=f"variant-{situation}-{lang}", email=f"{lang}@example.test")
        user.profile = SimpleNamespace(language=lang)
        notification = SimpleNamespace(notification_type="variant-multipart", content={"title_key": "Title", "body_key": situation, "params": {"job": "Build42", "host": "Server42"}})
        assert dispatch.EmailDispatcher().deliver(notification, SimpleNamespace(user=user)).ok
        message = mail.outbox[-1]
        # The hidden preview line is cut out of the HTML and checked on its own.
        html = message.alternatives[0][0]
        hidden = re.search(r'<div style="display:none;[^"]*">(.*?)</div>', html)
        first_line = (
            f"Legacy {situation} {lang}" if situation == "incomplete"
            else f"Rendered {situation} impact {lang} Build42 Server42"
        )
        assert hidden.group(1) == first_line
        for part in (message.body, html[:hidden.start()] + html[hidden.end():]):
            if situation == "incomplete":
                assert part.count(f"Legacy {situation} {lang}") == 1
                assert "Default impact" not in part and "incomplete-impact" not in part
            else:
                assert part.count(f"Rendered {situation} impact {lang} Build42 Server42") == 1
                expected = [f"Rendered {situation} {key} {lang} Build42 Server42" for key in ("label1", "value1", "label2", "value2", "detail")]
                assert [part.index(value) for value in expected] == sorted(part.index(value) for value in expected)
                assert "Legacy" not in part
            assert not re.search(r"\{\w+\}", part)
            assert all(f"{situation}-{key}" not in part for key in ("impact", "label1", "value1", "label2", "value2", "detail"))
