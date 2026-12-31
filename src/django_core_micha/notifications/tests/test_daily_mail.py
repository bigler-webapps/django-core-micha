from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.utils import timezone

from django_core_micha.notifications import prefs
from django_core_micha.notifications.api import notify
from django_core_micha.notifications.delivery import EmailOutcome
from django_core_micha.notifications.mail_parts import write_moment
from django_core_micha.notifications.models import (
    NotificationCategoryChannelPreference,
    NotificationDelivery,
    NotificationPreference,
    NotificationRecipient,
    PushSubscription,
)
from django_core_micha.notifications.text_registry import _REGISTRY as TEXTS
from django_core_micha.notifications.todo import digests, registry
from django_core_micha.notifications.todo.engine import TODO_TIMEZONE
from django_core_micha.notifications.todo.registry import TodoSeed, TodoTypeConfig
from django_core_micha.notifications.types import NotificationType, _REGISTRY, register_notification_type
from tests.testapp.models import Widget


def _clear():
    registry._PROVIDERS.clear(); registry._CONFIGS.clear(); registry._CANDIDATE_USERS.clear(); _REGISTRY.clear()
    prefs._DECLARED_ON.clear(); prefs._MAIL_FOOTERS.clear(); prefs._IMPORTANT_LEVEL.clear()


@pytest.fixture(autouse=True)
def app_setup(settings):
    registries = (
        registry._PROVIDERS, registry._CONFIGS, registry._CANDIDATE_USERS, _REGISTRY,
        prefs._DECLARED_ON, prefs._MAIL_FOOTERS,
    )
    saved = [entries.copy() for entries in registries]
    saved_level = list(prefs._IMPORTANT_LEVEL)
    _clear()
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.PUBLIC_ORIGIN = "https://example.test"
    prefs.declare_channel_default("important", "email", settings_url="/settings")
    prefs.declare_channel_default("important", "push")
    prefs.register_important_level("important")
    mail.outbox = []
    yield
    _clear()
    for entries, previous in zip(registries, saved):
        entries.update(previous)
    prefs._IMPORTANT_LEVEL[:] = saved_level


def _user(name="daily", *, email_opt_in=True):
    user = get_user_model().objects.create_user(username=name, email=f"{name}@example.test")
    user.profile = SimpleNamespace(language="de")
    if email_opt_in:
        NotificationPreference.objects.create(user=user, email_opt_in=True)
    return user


def _reminders(user, levels, content=None, **hooks):
    """One reminder per title, due in three days; ``levels`` may be changed between runs."""
    widgets = {title: Widget.objects.create(name=title) for title in levels}
    due = timezone.now() + timedelta(days=3)
    registry.register_todo_provider(
        "task",
        lambda user, now: [
            TodoSeed("task", user, {"title": title, **(content or {})}, widgets[title],
                     due_base_resolver=lambda base: due, level=level)
            for title, level in levels.items()
        ],
        config=TodoTypeConfig(type_key="task", due="start", always_visible=True, **hooks),
        candidate_users_fn=lambda now: [user],
    )
    return due


def _push(monkeypatch, user, outcome=EmailOutcome.ACCEPTED):
    PushSubscription.objects.get_or_create(
        user=user, endpoint=f"https://push.test/{user.pk}", defaults={"p256dh": "key", "auth": "auth"},
    )
    sent = []

    def send(**kwargs):
        sent.append(kwargs)
        return {user.id: outcome}

    monkeypatch.setattr(digests, "_send_push", send)
    return sent


def _run():
    return digests.send_todo_digests(timezone.now())


def _statuses(channel):
    return list(NotificationDelivery.objects.filter(channel=channel).values_list("status", flat=True))


@pytest.mark.django_db
def test_one_mail_lists_important_reminders_first():
    user = _user()
    _reminders(user, {"Pack list": None, "Fee open": "important"})

    assert _run().digests_sent == 1
    assert _run().digests_sent == 0

    assert len(mail.outbox) == 1
    assert mail.outbox[0].subject == "Fee open und 1 weitere Erinnerung"
    assert mail.outbox[0].body.index("Fee open") < mail.outbox[0].body.index("Pack list")
    assert "https://example.test/settings" in mail.outbox[0].body


@pytest.mark.django_db
def test_only_the_parts_the_person_has_on_are_sent():
    only_important = _user("important-only", email_opt_in=False)
    _reminders(only_important, {"Pack list": None, "Fee open": "important"})
    _run()
    assert "Fee open" in mail.outbox[-1].body and "Pack list" not in mail.outbox[-1].body

    only_others = _user("others-only")
    NotificationCategoryChannelPreference.set_category_channel(only_others, "important", "email", False)
    _reminders(only_others, {"Bring cake": None, "Sign form": "important"})
    _run()
    assert "Bring cake" in mail.outbox[-1].body and "Sign form" not in mail.outbox[-1].body


def _queue(user, title):
    register_notification_type(NotificationType(
        key=f"news-{title}", category="system", mode="event", resolution="user-done", active=True,
    ))
    return notify(
        type=f"news-{title}", recipients=[user], content={"title_key": title, "body_key": "Text"},
        channels=["email"], level="important", daily=True,
    )


@pytest.mark.django_db
def test_waiting_messages_are_sent_once_unless_seen_or_old():
    user = _user(email_opt_in=False)
    fresh, seen, old = _queue(user, "Fresh"), _queue(user, "Seen"), _queue(user, "Old")
    assert not mail.outbox
    NotificationRecipient.objects.filter(notification=seen).update(seen_at=timezone.now())
    NotificationDelivery.objects.filter(recipient__notification=old).update(
        created_at=timezone.now() - timedelta(days=4)
    )

    _run()
    _run()

    assert len(mail.outbox) == 1
    assert mail.outbox[0].subject == "Fresh"
    assert "Seen" not in mail.outbox[0].body and "Old" not in mail.outbox[0].body
    assert NotificationDelivery.objects.get(recipient__notification=fresh).status == "sent"
    for closed in (seen, old):
        assert NotificationDelivery.objects.get(recipient__notification=closed).status == "expired"


@pytest.mark.django_db
def test_a_message_sent_at_once_does_not_come_again():
    user = _user()
    notification = _queue(user, "Twice")
    for daily in (False, True):
        notify(
            type=notification.notification_type, recipients=[user], content=notification.content,
            channels=["email"], level="important", daily=daily,
        )
    _run()

    assert len(mail.outbox) == 1
    assert NotificationDelivery.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("failing", ["email", "push"])
def test_mail_and_push_are_recorded_apart(monkeypatch, failing):
    user = _user()
    _reminders(user, {"Fee open": "important"})
    pushed = _push(monkeypatch, user, EmailOutcome.FAILED if failing == "push" else EmailOutcome.ACCEPTED)
    if failing == "email":
        monkeypatch.setattr(digests, "_send_email", lambda **kwargs: {user.id: EmailOutcome.FAILED})

    _run()

    assert _statuses("email") == ["failed" if failing == "email" else "sent"]
    assert _statuses("push") == ["failed" if failing == "push" else "sent"]
    assert len(pushed) == 1


@pytest.mark.django_db
def test_nothing_is_recorded_for_push_without_a_device():
    user = _user()
    _reminders(user, {"Fee open": "important"})
    _run()
    assert _statuses("push") == []


@pytest.mark.django_db
def test_a_raised_level_adds_push_but_no_second_mail(monkeypatch):
    user = _user()
    levels = {"Fee open": None}
    _reminders(user, levels)
    pushed = _push(monkeypatch, user)
    _run()
    assert not pushed

    levels["Fee open"] = "important"
    _run()

    assert len(pushed) == 1 and len(mail.outbox) == 1


@pytest.mark.django_db
def test_grouped_reminders_count_together_and_are_sent_once():
    user = _user()
    due = _reminders(user, {"One": None, "Two": None}, group_key=lambda user, n: "both", send_once=True)

    assert _run().threshold_records_created == 1
    assert digests.send_todo_digests(due - timedelta(hours=12)).threshold_records_created == 0
    assert len(mail.outbox) == 1 and "Two" in mail.outbox[0].body


@pytest.mark.django_db
@pytest.mark.parametrize("hooks", [
    {"sent_thresholds": lambda user, notifications, channel: {"t1"}},
    {"is_dismissed": lambda user, recipient: True},
    {"may_send": lambda user, recipient, channel, now: False},
])
def test_app_hooks_can_hold_a_reminder_back(hooks):
    user = _user()
    _reminders(user, {"Fee open": None}, **hooks)

    assert _run().digests_sent == 0
    assert not mail.outbox
    assert "sent" not in _statuses("email")


@pytest.mark.django_db
def test_without_a_hold_back_hook_the_reminder_goes_out():
    _reminders(_user(), {"Fee open": None})

    assert _run().digests_sent == 1
    assert len(mail.outbox) == 1


@pytest.mark.django_db
def test_a_line_break_in_a_title_does_not_stop_the_mail():
    _reminders(_user(), {"Fee open": None}, content={"title": "Fee\r\nopen"})

    assert _run().digests_sent == 1
    assert mail.outbox[0].subject == "Fee open"


@pytest.mark.django_db
def test_no_mail_threshold_is_claimed_without_an_address():
    user = _user()
    _reminders(user, {"Fee open": "important"})
    user.email = ""
    user.save(update_fields=["email"])

    assert _run().threshold_records_created == 0
    assert _statuses("email") == []


@pytest.mark.django_db
def test_the_last_check_gets_the_time_of_the_run():
    user = _user()
    seen = []
    _reminders(user, {"Fee open": None}, may_send=lambda user, recipient, channel, now: seen.append(now) or True)
    started_for = timezone.now() + timedelta(hours=1)

    digests.send_todo_digests(started_for)

    assert seen == [started_for]


@pytest.mark.django_db
@pytest.mark.parametrize("content, expected", [
    ({"title_key": "app.unregistered"}, "Fee open"),
    ({"title_key": "app.registered"}, "Registration fee"),
    ({"title_key": "app.unregistered", "title": ""}, "task"),
], ids=["app.unregistered-Fee open", "app.registered-Registration fee", "empty-title"])
def test_a_reminder_is_named_by_readable_text(monkeypatch, content, expected):
    monkeypatch.setitem(TEXTS, "app.registered", {"de": "Registration fee", "en": "Registration fee"})
    user = _user()
    _reminders(user, {"Fee open": None}, content=content)

    _run()

    assert mail.outbox[0].subject == expected
    assert expected in mail.outbox[0].body and content["title_key"] not in mail.outbox[0].body


@pytest.mark.django_db
def test_waiting_messages_expire_without_an_address():
    user = _user()
    fresh, old = _queue(user, "Fresh"), _queue(user, "Old")
    NotificationDelivery.objects.filter(recipient__notification=old).update(
        created_at=timezone.now() - timedelta(days=4)
    )
    user.email = ""
    user.save(update_fields=["email"])

    _run()

    assert NotificationDelivery.objects.get(recipient__notification=old).status == "expired"
    assert NotificationDelivery.objects.get(recipient__notification=fresh).status == "queued"


@pytest.mark.django_db
def test_claims_are_released_when_collecting_messages_fails(monkeypatch):
    user = _user()
    _reminders(user, {"Fee open": None})

    def fail(*args):
        raise RuntimeError("messages unavailable")

    monkeypatch.setattr(digests, "_claim_messages", fail)

    assert _run().digests_sent == 0
    assert _statuses("email") == ["not_attempted"]


@pytest.mark.django_db
@pytest.mark.parametrize("channel", ["email", "push"])
def test_the_first_claim_is_released_when_the_next_one_fails(monkeypatch, channel):
    user = _user()
    _reminders(user, {"Fee open": "important", "Bus fee": "important"})
    _push(monkeypatch, user)
    claim = digests._get_digest_delivery_with_retry
    calls = []

    def fail_second(**kwargs):
        if kwargs.get("channel", "email") == channel:
            calls.append(kwargs)
            if len(calls) == 2:
                raise RuntimeError("claim unavailable")
        return claim(**kwargs)

    monkeypatch.setattr(digests, "_get_digest_delivery_with_retry", fail_second)

    _run()

    assert _statuses(channel) == ["not_attempted"]


@pytest.mark.django_db
@pytest.mark.parametrize("link, url", [("/fees", "/fees"), ("javascript:alert(1)", "/")])
def test_push_carries_only_the_important_reminder(monkeypatch, link, url):
    user = _user()
    _reminders(user, {"Pack list": None, "Fee open": "important"}, content={"link": link})
    pushed = _push(monkeypatch, user)

    _run()

    assert len(pushed) == 1
    assert pushed[0]["title"] == "Fee open"
    assert pushed[0]["url"] == url
    assert pushed[0]["body"].startswith("Fällig am ")
    assert "Pack list" not in str(pushed[0])


@pytest.mark.django_db
def test_an_event_reminder_shows_its_date_alone_in_the_mail_but_not_in_the_push(monkeypatch):
    user = _user()
    due = _reminders(user, {"Camp": "important"}, content={"due_kind": "event"})
    pushed = _push(monkeypatch, user)

    _run()

    written = write_moment(due.astimezone(TODO_TIMEZONE).date(), "de")
    for body in (mail.outbox[0].body, mail.outbox[0].alternatives[0][0]):
        assert written in body and "Fällig am" not in body
    assert pushed[0]["body"] == f"Fällig am {written}"


@pytest.mark.django_db
@pytest.mark.parametrize("content, shown", [
    ({"due": "2026-12-29", "due_kind": "event"}, ["29. Dezember 2026"]),
    ({"email": {"items": [
        {"name": "Camp", "due": "2026-12-29", "due_kind": "event"},
        {"name": "Fee", "due": "2027-06-30", "due_kind": "unknown"},
    ]}}, ["29. Dezember 2026", "Fällig am 30. Juni 2027"]),
], ids=["content", "items"])
def test_a_waiting_message_can_name_an_event(content, shown):
    user = _user(email_opt_in=False)
    register_notification_type(NotificationType(
        key="camp", category="system", mode="event", resolution="user-done", active=True,
    ))
    notify(
        type="camp", recipients=[user], content={"title_key": "Camp", "body_key": "Text", **content},
        channels=["email"], level="important", daily=True,
    )

    _run()

    for body in (mail.outbox[0].body, mail.outbox[0].alternatives[0][0]):
        assert all(value in body for value in shown)
        assert "Fällig am 29." not in body


@pytest.mark.django_db
def test_a_failing_history_hook_skips_only_its_own_group():
    def history(user, notifications, channel):
        if any(notification.content["title"] == "Broken" for notification in notifications):
            raise RuntimeError("history unavailable")
        return set()

    user = _user()
    _reminders(user, {"Broken": None, "Fee open": None}, sent_thresholds=history)

    assert _run().digests_sent == 1
    assert "Fee open" in mail.outbox[0].body and "Broken" not in mail.outbox[0].body


@pytest.mark.django_db
def test_choice_switched_off_after_the_claim_stops_the_mail(monkeypatch):
    user = _user()
    _reminders(user, {"Fee open": "important"})
    claim = digests._get_digest_delivery_with_retry

    def claim_then_switch_off(**kwargs):
        result = claim(**kwargs)
        NotificationCategoryChannelPreference.set_category_channel(user, "important", "email", False)
        return result

    monkeypatch.setattr(digests, "_get_digest_delivery_with_retry", claim_then_switch_off)

    assert _run().digests_sent == 0
    assert not mail.outbox
    assert _statuses("email") == ["not_attempted"]
