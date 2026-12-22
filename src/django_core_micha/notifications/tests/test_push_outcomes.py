import pytest
from django.contrib.auth import get_user_model

from django_core_micha.notifications import delivery
from django_core_micha.notifications.delivery import EmailOutcome
from django_core_micha.notifications.models import PushSubscription


class _PushError(Exception):
    def __init__(self, status_code):
        super().__init__(status_code)
        self.response = type("Response", (), {"status_code": status_code})()


@pytest.mark.django_db
@pytest.mark.parametrize("key, title", [("", "Title"), ("private", "T" * 5000)], ids=["no-key", "too-large"])
def test_a_push_that_is_never_tried_is_not_attempted(settings, monkeypatch, key, title):
    settings.VAPID_PRIVATE_KEY = key
    user = get_user_model().objects.create_user(username="untried", email="untried@example.test")
    PushSubscription.objects.create(user=user, endpoint="https://push.test/untried", p256dh="key", auth="auth")
    calls = []
    monkeypatch.setattr(delivery, "webpush", lambda **kwargs: calls.append(kwargs))

    outcomes = delivery._send_push(title=title, body="B", url="/", users=[user], bypass_preference_check=True)

    assert outcomes == {user.id: EmailOutcome.NOT_ATTEMPTED}
    assert not calls


@pytest.mark.django_db
@pytest.mark.parametrize("devices, expected, remaining", [
    (("accepted", "failed"), EmailOutcome.ACCEPTED, 2),
    (("failed", "accepted"), EmailOutcome.ACCEPTED, 2),
    (("uncertain", "failed"), EmailOutcome.UNCERTAIN, 2),
    (("failed", "uncertain"), EmailOutcome.UNCERTAIN, 2),
    (("gone",), EmailOutcome.NOT_ATTEMPTED, 0),
])
def test_push_outcome_over_all_devices(settings, monkeypatch, devices, expected, remaining):
    settings.VAPID_PRIVATE_KEY = "private"
    user = get_user_model().objects.create_user(username="outcome", email="outcome@example.test")
    for device in devices:
        PushSubscription.objects.create(user=user, endpoint=f"https://push.test/{device}", p256dh="key", auth="auth")

    def send(**kwargs):
        device = kwargs["subscription_info"]["endpoint"].rsplit("/", 1)[1]
        if device == "failed":
            raise _PushError(500)
        if device == "gone":
            raise _PushError(410)
        if device == "uncertain":
            raise RuntimeError("no answer")

    monkeypatch.setattr(delivery, "WebPushException", _PushError)
    monkeypatch.setattr(delivery, "webpush", send)

    outcomes = delivery._send_push(title="T", body="B", url="/", users=[user], bypass_preference_check=True)

    assert outcomes == {user.id: expected}
    assert PushSubscription.objects.filter(user=user).count() == remaining
