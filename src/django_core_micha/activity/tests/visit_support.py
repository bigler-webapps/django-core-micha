"""Shared doubles and helpers for the visit counting tests (DCM-ACT-2).

Not a test module. The tests drive the feature through the endpoints, the
services an app calls and the nightly command; this module only builds the
surroundings: a configurable policy, people, a fixed clock and small readers.
"""

from __future__ import annotations

import contextlib
import datetime
from collections import Counter
from io import StringIO
from unittest import mock
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from rest_framework.test import APIClient

from django_core_micha.activity.models import (
    ActivityObjectFinal,
    ActivityOpening,
    ActivityVisit,
    ActivityVisitSum,
)
from django_core_micha.activity.policy import register_activity_policy, unregister_activity_policy
from django_core_micha.activity.visit_recording import record_visit

APP_KEY = "visit-app"
WIDGET = "testapp.widget"
AREAS = {"program": "Programme", "participants": "Participants", "documents": "Documents"}
ZURICH = ZoneInfo("Europe/Zurich")
PATHS = {
    "record": "/activity/visits/",
    "numbers": "/activity/visits/numbers/",
    "areas": "/activity/visits/areas/",
    "compare": "/activity/visits/compare/",
    "object": "/activity/visits/object/",
}


# -- the clock ---------------------------------------------------------------


def moment(value) -> datetime.datetime:
    """`'2026-12-24'` is noon in the app's zone; `'2026-03-28T23:00:00Z'` is that UTC instant."""
    if isinstance(value, datetime.datetime):
        return value
    if isinstance(value, datetime.date):
        return datetime.datetime.combine(value, datetime.time(12), tzinfo=ZURICH)
    if len(value) == 10:
        return moment(datetime.date.fromisoformat(value))
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


@contextlib.contextmanager
def frozen(value):
    with mock.patch("django.utils.timezone.now", return_value=moment(value)):
        yield


# -- policies ----------------------------------------------------------------


class Policy:
    """A complete policy driven by plain attributes; every call is counted in `calls`."""

    def __init__(self):
        self.areas = dict(AREAS)
        self.recorders = None  # None: every signed-in person; else a set of user pks
        self.refused_scopes: set[str] = set()  # object ids nobody may be recorded in
        self.extra_scopes: list = []  # (content type or label, object id) added to every visit
        self.readers = None  # None: every signed-in person; else a set of user pks
        self.readable_scopes = None  # None: every object id; else the object ids a reader may read
        self.readable: list = []  # what readable_visit_objects returns for a reader
        self.expected: dict = {}  # object id -> user pks
        self.retention = None
        self.ended: set[str] = set()
        self.failure = None  # raised by ended_objects
        self.expected_failure = None  # raised by expected_people
        self.calls: Counter = Counter()
        self.ended_asked: list = []

    def visit_areas(self, *, app_key):
        return self.areas

    def can_record_visit(self, *, actor, app_key, content_type, object_id):
        return (self.recorders is None or actor.pk in self.recorders) and object_id not in self.refused_scopes

    def visit_scopes(self, *, actor, app_key, content_type, object_id, area):
        return [(content_type, object_id), *self.extra_scopes]

    def is_impersonating(self, *, request):
        return request.META.get("HTTP_X_ACT_AS") == "1"

    def can_read_visits(self, *, actor, app_key, content_type, object_id):
        return (self.readers is None or actor.pk in self.readers) and (
            self.readable_scopes is None or object_id in self.readable_scopes
        )

    def readable_visit_objects(self, *, actor, app_key, content_type):
        self.calls["readable_visit_objects"] += 1
        return list(self.readable) if self.readers is None or actor.pk in self.readers else []

    def expected_people(self, *, app_key, content_type, object_ids):
        self.calls["expected_people"] += 1
        if self.expected_failure is not None:
            raise self.expected_failure
        return {oid: self.expected[oid] for oid in object_ids if oid in self.expected}

    def visit_retention_days(self, *, app_key):
        return self.retention

    def ended_objects(self, *, app_key, content_type, object_ids):
        self.ended_asked.append(list(object_ids))
        if self.failure is not None:
            raise self.failure
        return [oid for oid in object_ids if oid in self.ended]


class Only:
    """The inner policy seen through a few of its methods; every other method does not exist."""

    def __init__(self, inner, *names):
        self._inner, self._names = inner, names

    def __getattr__(self, name):
        if name in self._names:
            return getattr(self._inner, name)
        raise AttributeError(name)


class LegacyPolicy:
    """What an app that only uses the former ping/query declares."""

    def can_read_activity(self, **kwargs):
        return True

    def can_record_activity(self, **kwargs):
        return True


# -- fixtures (import into the test module) ----------------------------------


@pytest.fixture
def app_settings(settings):
    settings.TIME_ZONE = "Europe/Zurich"
    settings.ROOT_URLCONF = "django_core_micha.api_urls"
    cache.clear()


@pytest.fixture
def register(app_settings):
    keys = []

    def _register(policy, app_key=APP_KEY):
        unregister_activity_policy(app_key)
        register_activity_policy(app_key, policy)
        keys.append(app_key)
        return policy

    yield _register
    for key in keys:
        unregister_activity_policy(key)


@pytest.fixture
def policy(register):
    return register(Policy())


@pytest.fixture
def widget(db):
    # Imported here: a shipped module must import without the repository's `tests`.
    from tests.testapp.models import Widget

    return Widget.objects.create(name="Scope A")


# -- people, requests, readers ----------------------------------------------


def people(count, *, start=0):
    """Signed-in people with recognisable names, e-mails and ids (ids 880001 and up)."""
    model = get_user_model()
    return [
        model.objects.create_user(
            id=880001 + start + i,
            username=f"person-{start + i}-name",
            email=f"person{start + i}-mail@secret.example",
        )
        for i in range(count)
    ]


def identifiers(users) -> list[str]:
    return [token for user in users for token in (user.username, user.email, str(user.pk))]


def api(user=None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    return client


def pk_of(scope) -> str:
    return str(getattr(scope, "pk", scope))


def post_visit(client, scope, area="program", *, app_key=APP_KEY, content_type=WIDGET, on=None, headers=None, **extra):
    body = {"app_key": app_key, "content_type": content_type, "object_id": pk_of(scope), "area": area, **extra}
    with frozen(on) if on else contextlib.nullcontext():
        return client.post(PATHS["record"], body, format="json", **(headers or {}))


def read(client, endpoint, scope=None, *, on=None, app_key=APP_KEY, content_type=WIDGET, **params):
    query = {"app_key": app_key, "content_type": content_type, **params}
    if scope is not None:
        query["object_id"] = pk_of(scope)
    with frozen(on) if on else contextlib.nullcontext():
        return client.get(PATHS[endpoint], query)


def visit(user, scope, area="program", *, on, app_key=APP_KEY):
    """Record one visit through the service the app calls, at the given time."""
    with frozen(on):
        return record_visit(
            actor=user, app_key=app_key, content_type_label=WIDGET, object_id=pk_of(scope), area=area
        )


def forget(on) -> str:
    """Run the nightly command with the clock at `on`."""
    out = StringIO()
    with frozen(on):
        call_command("forget_activity_visits", stdout=out)
    return out.getvalue()


def snapshot() -> dict:
    """Everything the counting stores, in a form that compares equal when nothing changed."""
    return {
        model.__name__: sorted(repr(row) for row in model.objects.values_list())
        for model in (ActivityVisit, ActivityOpening, ActivityVisitSum, ActivityObjectFinal)
    }
