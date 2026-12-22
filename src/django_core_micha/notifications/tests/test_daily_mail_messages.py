from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from django_core_micha.notifications.api import notify
from django_core_micha.notifications.delivery import EmailOutcome
from django_core_micha.notifications.models import (
    Notification,
    NotificationCategoryChannelPreference,
    NotificationDelivery,
    NotificationRecipient,
)
from django_core_micha.notifications.todo import digests
from django_core_micha.notifications.types import NotificationType, register_notification_type

from .test_daily_mail import _push, _queue, _reminders, _run, _statuses, _user, app_setup  # noqa: F401  (autouse fixture)


CONTENT = {
    "title_key": "Costs", "body_key": "Text",
    "email": {"items": [{"name": "Camp fee", "amount": "CHF 10", "link": "/camp"}, {"name": "Bus fee"}]},
}


@pytest.mark.django_db
@pytest.mark.parametrize("daily", [True, False])
def test_a_message_lists_its_items_in_the_daily_mail_and_at_once(daily):
    user = _user()
    register_notification_type(NotificationType(
        key="costs", category="system", mode="event", resolution="user-done", active=True,
    ))

    notify(type="costs", recipients=[user], content=CONTENT, channels=["email"], level="important", daily=daily)
    if daily:
        assert not mail.outbox
        _run()

    assert len(mail.outbox) == 1
    assert mail.outbox[0].subject == "Camp fee und 1 weitere Meldung"
    for value in ("Camp fee", "CHF 10", "https://example.test/camp", "Bus fee"):
        assert value in mail.outbox[0].body and value in mail.outbox[0].alternatives[0][0]


@pytest.mark.django_db
def test_a_message_sent_by_the_daily_run_is_not_sent_again_at_once():
    user = _user()
    notification = _queue(user, "Once")
    _run()

    notify(
        type=notification.notification_type, recipients=[user], content=notification.content,
        channels=["email"], level="important",
    )

    assert len(mail.outbox) == 1


@pytest.mark.django_db
def test_a_waiting_message_notified_at_once_no_longer_waits():
    user = _user()
    notification = _queue(user, "Now")

    notify(
        type=notification.notification_type, recipients=[user], content=notification.content,
        channels=["email"], level="important",
    )

    assert len(mail.outbox) == 1
    assert NotificationDelivery.objects.get().digest_threshold is None
    _run()
    assert len(mail.outbox) == 1


@pytest.mark.django_db
@pytest.mark.parametrize("model, field", [
    (Notification, "expires_at"), (NotificationRecipient, "dismissed_at"),
    (NotificationRecipient, "done_at"), (Notification, "resolved_at"),
])
def test_a_waiting_message_that_is_closed_expires(model, field):
    _queue(_user(), "Closed")
    model.objects.update(**{field: timezone.now() - timedelta(minutes=1)})

    _run()

    assert not mail.outbox
    assert NotificationDelivery.objects.get().status == "expired"


@pytest.mark.django_db
@pytest.mark.parametrize("choice, mails, status", [(True, 1, "sent"), (False, 0, "queued")])
def test_a_critical_message_for_the_daily_mail_follows_the_choice(choice, mails, status):
    user = _user()
    register_notification_type(NotificationType(
        key="alarm", category="system", mode="event", resolution="user-done", active=True, critical=True,
    ))
    NotificationCategoryChannelPreference.set_category_channel(user, "important", "email", choice)

    notify(
        type="alarm", recipients=[user], content={"title_key": "Alarm", "body_key": "Text"},
        channels=["email"], level="important", daily=True,
    )
    assert not mail.outbox
    _run()

    assert len(mail.outbox) == mails
    assert NotificationDelivery.objects.get().status == status


@pytest.mark.django_db
def test_a_group_is_not_sent_again_when_its_first_reminder_goes_away(monkeypatch):
    user = _user()
    levels = {"One": "important", "Two": "important"}
    _reminders(user, levels, group_key=lambda user, notification: "both")
    pushed = _push(monkeypatch, user)
    assert _run().threshold_records_created == 2

    del levels["One"]
    _run()

    assert NotificationRecipient.objects.count() == 1
    assert len(mail.outbox) == len(pushed) == 1


@pytest.mark.django_db
@pytest.mark.parametrize("outcome, attempts, rows", [(EmailOutcome.FAILED, 2, 1), (EmailOutcome.UNCERTAIN, 1, 2)])
def test_only_a_failed_group_send_is_tried_again(monkeypatch, outcome, attempts, rows):
    user = _user()
    _reminders(user, {"One": "important", "Two": "important"}, group_key=lambda user, notification: "both")
    mails = []
    monkeypatch.setattr(digests, "_send_email", lambda **kwargs: mails.append(kwargs) or {user.id: outcome})
    pushed = _push(monkeypatch, user, outcome)

    _run()
    _run()

    assert len(mails) == len(pushed) == attempts
    assert _statuses("email") == _statuses("push") == [outcome.value] * rows
