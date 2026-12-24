"""Surroundings of the device action tests (DCM-PWA-1).

Not a test module. It holds a small DRF view that calls `run_action` on a real
database model (`django.contrib.auth.models.Group`: renaming a group is "one
tick"), a URLconf for it, a fixed clock and the helpers that drive the view over
HTTP the way a device does.
"""

from __future__ import annotations

import contextlib
import datetime
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import path
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.test import APIClient
from rest_framework.views import APIView

from django_core_micha.offline.actions import run_action

UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)
ZERO = datetime.timedelta(0)
MINUTE = datetime.timedelta(minutes=1)
HOUR = datetime.timedelta(hours=1)
DAY = datetime.timedelta(days=1)

class Hooks:
    """What the test view does inside `check` and `apply`; every call is recorded."""

    def __init__(self):
        self.checked: list = []  # one entry per run of check
        self.applied: list = []  # one entry per run of apply
        self.in_check = None  # callable(pk) run inside check, before the lookup
        self.in_apply = None  # callable(group) run inside apply after the write; its result is returned


HOOKS = Hooks()


class RenameGroup(APIView):
    """The app's own view: renames a group; the target is that group's name."""

    authentication_classes: list = []  # force_authenticate drives who is signed in
    permission_classes = [AllowAny]
    throttle_classes: list = []  # the core limits device actions itself

    def post(self, request, pk):
        new_name = request.data.get("name", "renamed")
        hooks = HOOKS

        def check():
            hooks.checked.append(pk)
            if hooks.in_check:
                hooks.in_check(pk)
            return Group.objects.get(pk=pk)

        def apply(group):
            hooks.applied.append(new_name)
            group.name = new_name
            group.save(update_fields=["name"])
            if hooks.in_apply:
                return hooks.in_apply(group)
            return Response({"name": group.name})

        return run_action(request, target=target_of(pk), check=check, apply=apply)


urlpatterns = [path("groups/<int:pk>/rename/", RenameGroup.as_view())]


# -- the clock ---------------------------------------------------------------


@contextlib.contextmanager
def frozen(value):
    with mock.patch("django.utils.timezone.now", return_value=value):
        yield


def stamp(value: datetime.datetime, zone: datetime.tzinfo = UTC) -> str:
    text = value.astimezone(zone).isoformat()
    return text.replace("+00:00", "Z")


# -- people and requests -------------------------------------------------------


def make_user(label: str):
    return get_user_model().objects.create_user(
        username=f"person-{label}-offline-name", email=f"person-{label}@offline-secret.example"
    )


def api(user=None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    return client


def target_of(group) -> str:
    return f"group-name:{getattr(group, 'pk', group)}"


def name_of(group) -> str:
    return Group.objects.get(pk=group.pk).name


def send(
    client,
    group,
    name,
    *,
    action_id=None,
    ago=ZERO,
    skew=ZERO,
    now=NOW,
    extra=None,
    zone=UTC,
):
    """One call of the view.

    Without `action_id` it is an ordinary change with a network. With it the call
    is a device action: the person acted `ago` before sending, and the device clock
    is `skew` away from the server clock (`now`). `now=None` uses the real clock
    (for threads, where freezing the clock is not safe). `extra` overrides or
    (value `None`) removes request headers.
    """
    base = now if now is not None else datetime.datetime.now(UTC)
    headers = {}
    if action_id is not None:
        sent = base + skew
        headers = {
            "HTTP_X_ACTION_ID": str(action_id),
            "HTTP_X_ACTION_TIME": stamp(sent - ago, zone),
            "HTTP_X_DEVICE_TIME": stamp(sent, zone),
        }
    for key, value in (extra or {}).items():
        if value is None:
            headers.pop(key, None)
        else:
            headers[key] = value
    url = f"/groups/{getattr(group, 'pk', group)}/rename/"
    with frozen(now) if now is not None else contextlib.nullcontext():
        return client.post(url, {"name": name}, format="json", **headers)


def expect(response, answer, repeated=False):
    """A device action the core answered: HTTP 200 and exactly the two answer keys."""
    assert response.status_code == 200, response.content
    assert response.json() == {"answer": answer, "repeated": repeated}


def names_header(response, header: str) -> bool:
    """Whether a 400 body names `header`: keyed by it (DRF default) or listed under `errors`."""
    body = response.json()
    if header in body:
        return True
    return any(item.get("field") == header for item in body.get("errors", []))


def raising(exc):
    """A hook that raises `exc`; as `in_check` it first writes, so a rollback is visible."""

    def _raise(subject):
        pk = getattr(subject, "pk", subject)
        Group.objects.filter(pk=pk).update(name="written-by-hook")
        raise exc()

    return _raise
