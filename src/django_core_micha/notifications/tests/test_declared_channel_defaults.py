import pytest
from django.contrib.auth import get_user_model
from django.core import mail

from django_core_micha.notifications import prefs
from django_core_micha.notifications.api import notify
from django_core_micha.notifications.models import (
    NotificationCategoryChannelPreference,
    NotificationChannelDefault,
    NotificationDelivery,
    NotificationPreference,
    PushSubscription,
)
from django_core_micha.notifications.router import resolve_channels
from django_core_micha.notifications.types import NotificationType, _REGISTRY, register_notification_type


@pytest.fixture(autouse=True)
def isolated_declarations():
    saved = (set(prefs._DECLARED_ON), dict(prefs._MAIL_FOOTERS), list(prefs._IMPORTANT_LEVEL), dict(_REGISTRY))
    prefs._DECLARED_ON.clear(); prefs._MAIL_FOOTERS.clear(); prefs._IMPORTANT_LEVEL.clear(); _REGISTRY.clear()
    yield
    prefs._DECLARED_ON.clear(); prefs._MAIL_FOOTERS.clear(); prefs._IMPORTANT_LEVEL[:] = saved[2]; _REGISTRY.clear()
    prefs._DECLARED_ON.update(saved[0]); prefs._MAIL_FOOTERS.update(saved[1]); _REGISTRY.update(saved[3])


def _existing_user(name="declared"):
    user = get_user_model().objects.create_user(username=name, email=f"{name}@example.test")
    NotificationPreference.objects.create(user=user, email_opt_in=False, push_opt_in=False)
    return user


def _notice():
    ntype = NotificationType(key="notice", category="system", mode="event", resolution="user-done", active=True)
    register_notification_type(ntype)
    return ntype


@pytest.mark.django_db
def test_own_choice_then_declared_default_then_present_rules():
    user = _existing_user()
    assert prefs.is_channel_enabled(user, "important", "email") is False
    prefs.declare_channel_default("important", "email", settings_url="/settings")
    NotificationChannelDefault.set_channel_default(user, "email", False)

    assert prefs.is_channel_enabled(user, "important", "email") is True
    assert prefs.is_channel_enabled(user, "other", "email") is False
    assert prefs.is_channel_enabled(user, "important", "push") is False

    NotificationCategoryChannelPreference.set_category_channel(user, "important", "email", False)
    assert prefs.is_channel_enabled(user, "important", "email") is False


def test_an_email_default_must_name_the_settings_page():
    with pytest.raises(ValueError):
        prefs.declare_channel_default("important", "email")


@pytest.mark.django_db
def test_level_decides_push_in_the_router():
    user = _existing_user()
    ntype = _notice()
    PushSubscription.objects.create(user=user, endpoint="https://push.test/level", p256dh="key", auth="auth")
    prefs.declare_channel_default("important", "push")

    assert resolve_channels(ntype, user) == []
    assert resolve_channels(ntype, user, level="important") == ["push"]


@pytest.mark.parametrize("level", ["", "x" * 33, 7])
def test_notify_refuses_an_invalid_level(level):
    _notice()
    with pytest.raises(ValueError, match="level must be a category name"):
        notify(type="notice", recipients=[], content={}, level=level)


@pytest.mark.django_db
def test_level_decides_email_in_router_and_notify(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.PUBLIC_ORIGIN = "https://example.test"
    user = _existing_user()
    ntype = _notice()

    # Without a declaration a level changes nothing for this account.
    assert resolve_channels(ntype, user, level="important") == []

    prefs.declare_channel_default("important", "email", settings_url="/settings")
    assert resolve_channels(ntype, user) == []
    assert resolve_channels(ntype, user, level="important") == ["email"]

    mail.outbox = []
    notification = notify(
        type="notice", recipients=[user], content={"title_key": "Title", "body_key": "Body"}, level="important",
    )

    assert notification.category == "system"
    assert NotificationDelivery.objects.get().status == "sent"
    assert "https://example.test/settings" in mail.outbox[0].body
    assert 'href="https://example.test/settings"' in mail.outbox[0].alternatives[0][0]
