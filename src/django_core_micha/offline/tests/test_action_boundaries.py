"""Edges of the device actions: what an action may carry, when it changes nothing (DCM-PWA-1)."""

from __future__ import annotations

import ast
import pathlib
import uuid
from unittest import mock

import pytest
from django.contrib.auth.models import Group
from rest_framework.response import Response

import django_core_micha
from django_core_micha.auth.throttles import DeviceActionThrottle
from django_core_micha.offline.actions import note_change, run_action
from django_core_micha.offline.models import DeviceAction, TargetChange
from django_core_micha.offline.tests.action_support import (
    HOUR,
    expect,
    name_of,
    names_header,
    send,
    target_of,
)


def new_id():
    return uuid.uuid4()


# -- overtaken and failed ordinary calls change nothing -------------------------------


@pytest.mark.django_db
def test_an_overtaken_action_discards_what_check_wrote_and_the_answer_is_noted(group, owner_client, hooks):
    expect(send(owner_client, group, "newer", action_id=new_id(), ago=HOUR), "applied")
    hooks.in_check = lambda pk: Group.objects.filter(pk=pk).update(name="written-by-check")
    older = new_id()

    expect(send(owner_client, group, "older", action_id=older, ago=2 * HOUR), "overtaken")

    assert name_of(group) == "newer"  # the write of check is gone
    assert hooks.applied == ["newer"]
    assert DeviceAction.objects.get(action_id=older).answer == "overtaken"
    expect(send(owner_client, group, "older", action_id=older, ago=2 * HOUR), "overtaken", repeated=True)


@pytest.mark.django_db
@pytest.mark.parametrize("status", [400, 404, 500])
def test_an_ordinary_call_with_an_error_response_is_rolled_back_and_notes_nothing(
    group, owner_client, hooks, status
):
    hooks.in_check = lambda pk: Group.objects.filter(pk=pk).update(name="written-by-check")
    hooks.in_apply = lambda found: Response({"detail": "not possible"}, status=status)

    response = send(owner_client, group, "network")

    assert response.status_code == status
    assert response.json() == {"detail": "not possible"}
    assert name_of(group) == "start"  # what check and apply wrote is gone
    assert not TargetChange.objects.exists()
    hooks.in_check = hooks.in_apply = None
    expect(send(owner_client, group, "older", action_id=new_id(), ago=HOUR), "applied")
    assert name_of(group) == "older"


# -- an id belongs to one action on one target -------------------------------------------


@pytest.mark.django_db
def test_an_id_repeated_for_another_target_is_a_bad_request_and_runs_nothing(group, owner_client, hooks):
    other_group = Group.objects.create(name="other-start")
    action_id = new_id()
    expect(send(owner_client, group, "first", action_id=action_id), "applied")

    response = send(owner_client, other_group, "second", action_id=action_id)

    assert response.status_code == 400
    assert names_header(response, "X-Action-Id"), response.content
    assert hooks.checked == [group.pk]
    assert hooks.applied == ["first"]
    assert name_of(other_group) == "other-start"
    assert DeviceAction.objects.get().target == target_of(group)
    assert not TargetChange.objects.filter(target=target_of(other_group)).exists()


@pytest.mark.django_db
def test_an_id_repeated_for_another_target_is_refused_also_when_the_claim_fails(group, owner_client, hooks):
    other_group = Group.objects.create(name="other-start")
    action_id = new_id()
    expect(send(owner_client, group, "first", action_id=action_id), "applied")
    real_filter = DeviceAction.objects.filter
    lookups = []

    def stale_first_lookup(*args, **kwargs):
        # the first lookup still sees no row, as if the other call commits right after it
        lookups.append(1)
        return DeviceAction.objects.none() if len(lookups) == 1 else real_filter(*args, **kwargs)

    with mock.patch.object(DeviceAction.objects, "filter", side_effect=stale_first_lookup):
        response = send(owner_client, other_group, "second", action_id=action_id)

    assert response.status_code == 400
    assert names_header(response, "X-Action-Id"), response.content
    assert hooks.checked == [group.pk]
    assert hooks.applied == ["first"]
    assert DeviceAction.objects.get().target == target_of(group)


# -- the headers --------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("key", "header"),
    [("HTTP_X_ACTION_TIME", "X-Action-Time"), ("HTTP_X_DEVICE_TIME", "X-Device-Time")],
)
def test_a_time_without_zone_or_offset_is_a_bad_request(group, owner_client, hooks, key, header):
    response = send(owner_client, group, "ticked", action_id=new_id(), extra={key: "2026-12-24T12:00:00"})

    assert response.status_code == 400
    assert names_header(response, header), response.content
    assert hooks.applied == []
    assert not DeviceAction.objects.exists()
    assert not TargetChange.objects.exists()


@pytest.mark.django_db
def test_an_extreme_pair_of_times_is_refused_as_too_old(group, owner_client, hooks):
    extra = {"HTTP_X_ACTION_TIME": "0001-01-01T00:00:00Z", "HTTP_X_DEVICE_TIME": "9999-12-31T23:59:59Z"}

    expect(send(owner_client, group, "ticked", action_id=new_id(), extra=extra), "refused")

    assert hooks.checked == []
    assert name_of(group) == "start"


# -- the target the app names -----------------------------------------------------------------


@pytest.mark.parametrize("target", ["", "x" * 201, 5, None, b"pack"], ids=["empty", "too-long", "int", "none", "bytes"])
def test_a_target_that_is_no_string_of_1_to_200_characters_is_a_value_error(target):
    with pytest.raises(ValueError):
        run_action(None, target=target, check=lambda: None, apply=lambda checked: None)
    with pytest.raises(ValueError):
        note_change(target)


# -- the limit and the headers the browser may send ------------------------------------------


def test_the_device_action_rate_is_600_an_hour_when_the_app_has_no_such_scope(settings):
    settings.REST_FRAMEWORK = {"DEFAULT_THROTTLE_RATES": {"anon": "5/min"}}

    assert DeviceActionThrottle().get_rate() == "600/hour"


def test_the_core_cors_headers_allow_the_three_action_headers():
    base = pathlib.Path(django_core_micha.__file__).parent / "settings" / "settings_base.py"
    for node in ast.parse(base.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "CORS_ALLOW_HEADERS" for target in node.targets
        ):
            allowed = {part.value for part in ast.walk(node.value) if isinstance(part, ast.Constant)}
            break
    else:
        raise AssertionError("CORS_ALLOW_HEADERS not found in settings_base.py")

    assert {"X-Action-Id", "X-Action-Time", "X-Device-Time"} <= allowed
