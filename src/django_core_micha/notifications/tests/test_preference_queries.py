import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.notifications import prefs
from django_core_micha.notifications.models import (
    NotificationCategoryChannelPreference,
    NotificationChannelDefault,
    NotificationPreference,
)
from django_core_micha.notifications.views import ChannelMatrixView

CHANNELS = ["email", "push", "chip", "todo", "popup"]


def make_user(username):
    return get_user_model().objects.create_user(
        username=username, email=f"{username}@example.test", password="password"
    )


@pytest.fixture
def clean_registry(monkeypatch):
    monkeypatch.setattr(prefs, "_EDITABLE_CHANNEL_PAIRS", {})
    monkeypatch.setattr(prefs, "_DECLARED_ON", set())
    monkeypatch.setattr(prefs, "_MAIL_FOOTERS", {})


def get_rows(user):
    request = APIRequestFactory().get("/notifications/preferences/channel-matrix/")
    force_authenticate(request, user=user)
    return ChannelMatrixView.as_view()(request).data["results"]


def count_get_queries(user):
    with CaptureQueriesContext(connection) as queries:
        rows = get_rows(user)
    return rows, len(queries)


@pytest.mark.django_db
def test_query_count_does_not_grow_with_declared_pairs(clean_registry):
    user = make_user("pq-count")
    for index in range(2):
        prefs.register_editable_channel_pair(f"cat{index}", "email", f"label.{index}")
    rows_small, small = count_get_queries(user)

    for index in range(2, 20):
        prefs.register_editable_channel_pair(f"cat{index}", "push", f"label.{index}")
    rows_large, large = count_get_queries(user)

    assert (len(rows_small), len(rows_large)) == (2, 20)
    assert small == large
    assert large <= 5


@pytest.mark.django_db
@pytest.mark.parametrize("channel", CHANNELS)
def test_every_level_of_precedence_matches_is_channel_enabled(clean_registry, channel):
    user = make_user(f"pq-levels-{channel}")
    other = make_user(f"pq-levels-other-{channel}")
    for category in ("tier1on", "tier1off", "tier2", "tier3", "tier4on", "tier4off", "tier5"):
        prefs.register_editable_channel_pair(category, channel, f"label.{category}")
    prefs._DECLARED_ON.add(("tier2", channel))
    NotificationCategoryChannelPreference.set_category_channel(user, "tier1on", channel, True)
    NotificationCategoryChannelPreference.set_category_channel(user, "tier1off", channel, False)
    # Choices of another person have no influence.
    NotificationCategoryChannelPreference.set_category_channel(other, "tier5", channel, True)
    NotificationChannelDefault.set_channel_default(other, channel, True)
    legacy_channel = channel in ("email", "push")
    built_in = not legacy_channel

    for variant in (
        "channel-default-off",
        "channel-default-on",
        "legacy-on",
        "legacy-off",
        "nothing",
    ):
        NotificationChannelDefault.objects.filter(user=user).delete()
        NotificationPreference.objects.filter(user=user).delete()
        if variant == "channel-default-off":
            NotificationChannelDefault.set_channel_default(user, channel, False)
        elif variant == "channel-default-on":
            NotificationChannelDefault.set_channel_default(user, channel, True)
        elif variant in ("legacy-on", "legacy-off"):
            NotificationPreference.objects.create(
                user=user, email_opt_in=variant == "legacy-on", push_opt_in=variant == "legacy-on"
            )

        # Expected values written out from the precedence rule, not from the resolver.
        if variant == "channel-default-off":
            fallback = False
        elif variant == "channel-default-on":
            fallback = True
        elif variant == "legacy-on":
            fallback = True if legacy_channel else built_in
        elif variant == "legacy-off":
            fallback = False if legacy_channel else built_in
        else:
            fallback = built_in
        expected = {
            "tier1on": True,  # own choice wins
            "tier1off": False,  # own choice wins
            "tier2": True,  # declared on beats channel default and legacy opt-in
            "tier3": fallback,
            "tier4on": fallback,
            "tier4off": fallback,
            "tier5": fallback,  # the other person's choice is not used
        }

        rows = get_rows(user)
        assert len(rows) == 7
        for row in rows:
            assert row["effective_enabled"] is expected[row["category"]], (variant, row)
            assert row["effective_enabled"] is prefs.is_channel_enabled(
                user, row["category"], row["channel"]
            ), (variant, row)
