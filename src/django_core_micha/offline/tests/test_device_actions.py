"""Device actions: once, in order, by the server's clock, with rights and limits (F04 to F08).

An app's own DRF view (see `action_support`) calls `run_action` on a real model and is
driven over HTTP the way a device does.
"""

from __future__ import annotations

import datetime
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.contrib.auth.models import Group
from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import connections
from django.http import Http404
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from django_core_micha.offline.actions import note_change
from django_core_micha.offline.models import DeviceAction, TargetChange
from django_core_micha.offline.tests.action_support import (
    DAY,
    HOUR,
    MINUTE,
    NOW,
    ZERO,
    api,
    expect,
    frozen,
    name_of,
    names_header,
    raising,
    send,
    target_of,
)

pytestmark = pytest.mark.django_db


def new_id():
    return uuid.uuid4()


# -- F04: once ---------------------------------------------------------------


def test_first_call_is_applied_and_noted(owner, group, owner_client, hooks):
    action_id = new_id()

    expect(send(owner_client, group, "ticked", action_id=action_id, ago=HOUR), "applied")

    assert name_of(group) == "ticked"
    row = DeviceAction.objects.get()
    assert (row.user, row.action_id, row.target, row.answer) == (owner, action_id, target_of(group), "applied")
    assert row.happened_at == NOW - HOUR


def test_repeated_call_changes_nothing_and_gets_the_same_answer(group, owner_client, hooks):
    action_id = new_id()
    expect(send(owner_client, group, "first", action_id=action_id), "applied")
    type(group).objects.filter(pk=group.pk).update(name="edited-elsewhere")

    expect(send(owner_client, group, "second", action_id=action_id), "applied", repeated=True)

    assert name_of(group) == "edited-elsewhere"
    assert hooks.applied == ["first"]
    assert hooks.checked == [group.pk]  # check does not run on a repeated call
    assert DeviceAction.objects.count() == 1


def test_repeated_call_after_the_right_was_lost_still_gets_the_first_answer(group, owner_client, hooks):
    action_id = new_id()
    expect(send(owner_client, group, "first", action_id=action_id), "applied")
    hooks.in_check = raising(PermissionDenied)

    expect(send(owner_client, group, "first", action_id=action_id), "applied", repeated=True)

    assert len(hooks.checked) == 1


def test_a_repeated_overtaken_action_is_answered_overtaken_again(group, owner_client, hooks):
    expect(send(owner_client, group, "newer", action_id=new_id(), ago=HOUR), "applied")
    old_id = new_id()
    expect(send(owner_client, group, "older", action_id=old_id, ago=2 * HOUR), "overtaken")

    expect(send(owner_client, group, "older", action_id=old_id, ago=2 * HOUR), "overtaken", repeated=True)

    assert hooks.applied == ["newer"]


@pytest.mark.django_db(transaction=True)
def test_two_calls_with_the_same_id_at_the_same_moment_are_applied_once(app, owner, group, hooks):
    action_id = new_id()
    inside_apply = threading.Event()

    def slow(found):
        inside_apply.set()
        time.sleep(0.5)  # the first call stays uncommitted while the second one reaches the claim
        return Response({"name": found.name})

    hooks.in_apply = slow

    def call(start_after=None):
        try:
            if start_after is not None:
                assert start_after.wait(timeout=10)
            return send(api(owner), group, "once", action_id=action_id, ago=MINUTE, now=None)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(call), pool.submit(call, inside_apply)]
        responses = [future.result(timeout=60) for future in futures]

    bodies = sorted((r.json()["answer"], r.json()["repeated"]) for r in responses)
    assert [r.status_code for r in responses] == [200, 200]
    assert bodies == [("applied", False), ("applied", True)]
    assert hooks.applied == ["once"]
    assert name_of(group) == "once"
    assert DeviceAction.objects.count() == 1


@pytest.mark.parametrize("where", ["check", "apply"])
def test_a_failure_notes_nothing_and_the_same_id_can_be_sent_again(group, owner_client, hooks, where):
    def fail(*_):
        type(group).objects.filter(pk=group.pk).update(name="written-before-failing")
        raise RuntimeError("storage unavailable")

    setattr(hooks, f"in_{where}", fail)
    action_id = new_id()

    with pytest.raises(RuntimeError):
        send(owner_client, group, "first", action_id=action_id, ago=HOUR)

    assert name_of(group) == "start"
    assert not DeviceAction.objects.exists()
    assert not TargetChange.objects.exists()

    hooks.in_check = hooks.in_apply = None
    expect(send(owner_client, group, "first", action_id=action_id, ago=HOUR), "applied")
    assert name_of(group) == "first"


@pytest.mark.parametrize("status", [400, 409])
def test_an_error_response_of_apply_is_handed_back_and_nothing_is_noted(group, owner_client, hooks, status):
    hooks.in_apply = lambda found: Response({"detail": "not possible"}, status=status)
    action_id = new_id()

    response = send(owner_client, group, "first", action_id=action_id)

    assert response.status_code == status
    assert response.json() == {"detail": "not possible"}
    assert name_of(group) == "start"
    assert not DeviceAction.objects.exists()
    assert not TargetChange.objects.exists()

    hooks.in_apply = None
    expect(send(owner_client, group, "first", action_id=action_id), "applied")


# -- F05: in order -------------------------------------------------------------


def test_an_older_action_arriving_later_is_overtaken_and_changes_nothing(group, owner_client, hooks):
    expect(send(owner_client, group, "newer", action_id=new_id(), ago=HOUR), "applied")
    older = new_id()

    expect(send(owner_client, group, "older", action_id=older, ago=2 * HOUR), "overtaken")

    assert name_of(group) == "newer"
    assert hooks.applied == ["newer"]
    assert DeviceAction.objects.get(action_id=older).answer == "overtaken"
    assert len(hooks.checked) == 2  # the right is checked before anything is said about the target


def test_actions_arriving_in_order_are_all_applied(group, owner_client, hooks):
    expect(send(owner_client, group, "older", action_id=new_id(), ago=2 * HOUR), "applied")
    expect(send(owner_client, group, "newer", action_id=new_id(), ago=HOUR), "applied")

    assert name_of(group) == "newer"


def test_an_action_of_the_same_time_is_not_overtaken(group, owner_client):
    expect(send(owner_client, group, "first", action_id=new_id(), ago=HOUR), "applied")
    expect(send(owner_client, group, "second", action_id=new_id(), ago=HOUR), "applied")

    assert name_of(group) == "second"


def test_a_change_to_another_target_does_not_overtake(group, owner_client):
    sibling = Group.objects.create(name="sibling-start")
    expect(send(owner_client, sibling, "newer", action_id=new_id(), ago=MINUTE), "applied")

    expect(send(owner_client, group, "older", action_id=new_id(), ago=HOUR), "applied")


def test_a_change_made_with_a_network_counts_with_its_time(group, owner_client):
    assert send(owner_client, group, "network").json() == {"name": "network"}

    expect(send(owner_client, group, "older", action_id=new_id(), ago=HOUR), "overtaken")
    assert name_of(group) == "network"
    expect(send(owner_client, group, "same-moment", action_id=new_id(), ago=ZERO), "applied")


def test_network_and_device_changes_are_ordered_together(group, owner_client):
    expect(send(owner_client, group, "device", action_id=new_id(), ago=2 * HOUR), "applied")
    send(owner_client, group, "network")  # now

    expect(send(owner_client, group, "late-device", action_id=new_id(), ago=HOUR), "overtaken")

    assert name_of(group) == "network"


def test_a_change_noted_elsewhere_counts_too(group, owner_client):
    with frozen(NOW):
        note_change(target_of(group))

    expect(send(owner_client, group, "older", action_id=new_id(), ago=HOUR), "overtaken")
    expect(send(owner_client, group, "current", action_id=new_id()), "applied")


def test_an_ordinary_call_is_one_transaction_and_notes_nothing_when_it_fails(group, owner_client, hooks):
    hooks.in_check = lambda pk: type(group).objects.filter(pk=pk).update(name="written-by-check")
    hooks.in_apply = raising(RuntimeError)

    with pytest.raises(RuntimeError):
        send(owner_client, group, "network")

    assert name_of(group) == "start"
    hooks.in_check = hooks.in_apply = None
    expect(send(owner_client, group, "older", action_id=new_id(), ago=HOUR), "applied")


def test_an_ordinary_call_that_is_not_allowed_propagates_as_usual(group, owner_client, hooks):
    hooks.in_check = raising(PermissionDenied)

    response = send(owner_client, group, "network")

    assert response.status_code == 403
    assert name_of(group) == "start"
    assert not DeviceAction.objects.exists()
    hooks.in_check = None
    expect(send(owner_client, group, "older", action_id=new_id(), ago=HOUR), "applied")


# -- F06: the time -------------------------------------------------------------


@pytest.mark.parametrize("skew", [-3 * HOUR, 3 * HOUR, -400 * DAY, 400 * DAY], ids=["3h-behind", "3h-ahead", "400d-behind", "400d-ahead"])
def test_the_difference_of_the_device_clock_is_corrected(group, owner_client, skew):
    expect(send(owner_client, group, "ticked", action_id=new_id(), ago=10 * MINUTE, skew=skew), "applied")

    assert DeviceAction.objects.get().happened_at == NOW - 10 * MINUTE


def test_times_with_an_offset_are_corrected_the_same_way(group, owner_client):
    zone = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

    expect(send(owner_client, group, "ticked", action_id=new_id(), ago=10 * MINUTE, skew=2 * HOUR, zone=zone), "applied")

    assert DeviceAction.objects.get().happened_at == NOW - 10 * MINUTE


def test_a_device_clock_far_ahead_does_not_win_for_ever(group, owner_client):
    send(owner_client, group, "network", now=NOW - MINUTE)

    response = send(owner_client, group, "wrong-clock", action_id=new_id(), ago=5 * MINUTE, skew=400 * DAY)

    expect(response, "overtaken")
    assert name_of(group) == "network"


def test_a_device_clock_far_behind_does_not_lose_for_ever(group, owner_client):
    send(owner_client, group, "network", now=NOW - 10 * MINUTE)

    response = send(owner_client, group, "wrong-clock", action_id=new_id(), ago=5 * MINUTE, skew=-400 * DAY)

    expect(response, "applied")
    assert name_of(group) == "wrong-clock"


@pytest.mark.parametrize("ago", [-HOUR, -400 * DAY], ids=["1h-ahead", "400d-ahead"])
def test_no_action_lies_in_the_future(group, owner_client, ago):
    expect(send(owner_client, group, "ticked", action_id=new_id(), ago=ago), "applied")

    assert DeviceAction.objects.get().happened_at == NOW

    later = send(owner_client, group, "honest", action_id=new_id(), ago=MINUTE, now=NOW + 2 * MINUTE)
    expect(later, "applied")
    assert name_of(group) == "honest"


# -- F08: too old ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("ago", "skew", "answer"),
    [
        (31 * DAY, ZERO, "refused"),
        (29 * DAY, ZERO, "applied"),
        (31 * DAY, 400 * DAY, "refused"),
        (29 * DAY, -400 * DAY, "applied"),
    ],
    ids=["31d", "29d", "31d-wrong-clock", "29d-wrong-clock"],
)
def test_actions_older_than_thirty_days_are_refused(group, owner_client, hooks, ago, skew, answer):
    action_id = new_id()

    expect(send(owner_client, group, "ticked", action_id=action_id, ago=ago, skew=skew), answer)

    assert (name_of(group) == "ticked") is (answer == "applied")
    assert DeviceAction.objects.get(action_id=action_id).answer == answer
    expect(send(owner_client, group, "again", action_id=action_id, ago=ago, skew=skew), answer, repeated=True)


# -- F07: rights and the five answers ------------------------------------------------


@pytest.mark.parametrize("exc", [PermissionDenied, DjangoPermissionDenied])
@pytest.mark.parametrize("where", ["check", "apply"])
def test_a_lost_right_is_refused_and_everything_written_is_rolled_back(group, owner_client, hooks, exc, where):
    setattr(hooks, f"in_{where}", raising(exc))
    action_id = new_id()

    expect(send(owner_client, group, "ticked", action_id=action_id), "refused")

    assert name_of(group) == "start"
    assert DeviceAction.objects.get().answer == "refused"
    hooks.in_check = hooks.in_apply = None  # the right is back, the answer stays
    expect(send(owner_client, group, "ticked", action_id=action_id), "refused", repeated=True)
    assert len(hooks.checked) == 1
    # a refused action changed nothing, so an older action is not overtaken by it
    expect(send(owner_client, group, "later-id", action_id=new_id(), ago=HOUR), "applied")


@pytest.mark.parametrize("exc", [Http404, NotFound, ObjectDoesNotExist])
@pytest.mark.parametrize("where", ["check", "apply"])
def test_a_target_that_is_no_longer_there_is_answered_gone(group, owner_client, hooks, exc, where):
    setattr(hooks, f"in_{where}", raising(exc))
    action_id = new_id()

    expect(send(owner_client, group, "ticked", action_id=action_id), "gone")

    assert name_of(group) == "start"
    assert DeviceAction.objects.get().answer == "gone"
    hooks.in_check = hooks.in_apply = None
    expect(send(owner_client, group, "ticked", action_id=action_id), "gone", repeated=True)


def test_a_deleted_target_is_answered_gone(group, owner_client):
    pk = group.pk
    group.delete()

    expect(send(owner_client, pk, "ticked", action_id=new_id()), "gone")


def test_the_right_is_checked_before_overtaken_is_answered(group, owner_client, hooks):
    send(owner_client, group, "network")
    hooks.in_check = raising(PermissionDenied)

    expect(send(owner_client, group, "older", action_id=new_id(), ago=HOUR), "refused")


# -- F08: people and limits ------------------------------------------------------------


def test_an_id_of_one_person_is_no_repeat_for_another(group, owner_client, other_client):
    action_id = new_id()
    expect(send(owner_client, group, "mine", action_id=action_id, ago=2 * HOUR), "applied")

    expect(send(other_client, group, "theirs", action_id=action_id, ago=HOUR), "applied")

    assert name_of(group) == "theirs"
    assert DeviceAction.objects.filter(action_id=action_id).count() == 2


def test_an_id_of_one_person_does_not_tell_another_its_answer(group, owner_client, other_client, hooks):
    action_id = new_id()
    expect(send(owner_client, group, "mine", action_id=action_id), "applied")
    hooks.in_check = raising(PermissionDenied)

    expect(send(other_client, group, "theirs", action_id=action_id), "refused")

    hooks.in_check = None
    expect(send(owner_client, group, "mine", action_id=action_id), "applied", repeated=True)


def test_only_signed_in_people_can_send_a_device_action(group, hooks):
    response = send(api(), group, "ticked", action_id=new_id())

    assert response.status_code in (401, 403)
    assert hooks.applied == []
    assert not DeviceAction.objects.exists()


@pytest.mark.parametrize(
    ("extra", "header"),
    [
        ({"HTTP_X_ACTION_TIME": None}, "X-Action-Time"),
        ({"HTTP_X_DEVICE_TIME": None}, "X-Device-Time"),
        ({"HTTP_X_ACTION_ID": "not-a-uuid"}, "X-Action-Id"),
        ({"HTTP_X_ACTION_TIME": "yesterday"}, "X-Action-Time"),
        ({"HTTP_X_DEVICE_TIME": "noon"}, "X-Device-Time"),
    ],
    ids=["no-action-time", "no-device-time", "bad-id", "bad-action-time", "bad-device-time"],
)
def test_a_missing_or_malformed_header_is_a_bad_request_and_notes_nothing(group, owner_client, hooks, extra, header):
    response = send(owner_client, group, "ticked", action_id=new_id(), extra=extra)

    assert response.status_code == 400
    assert names_header(response, header), response.content
    assert hooks.applied == []
    assert name_of(group) == "start"
    assert not DeviceAction.objects.exists()
    assert not TargetChange.objects.exists()


def test_device_actions_are_limited_per_person_and_ordinary_calls_are_not(group, owner_client, other_client):
    for _ in range(600):
        assert send(owner_client, group, "x", action_id=new_id()).status_code == 200
    over_id = new_id()

    over = send(owner_client, group, "over", action_id=over_id)

    assert over.status_code == 429
    assert not DeviceAction.objects.filter(action_id=over_id).exists()
    assert DeviceAction.objects.count() == 600
    expect(send(other_client, group, "someone-else", action_id=new_id()), "applied")
    assert send(owner_client, group, "network").status_code == 200


# -- F09: nothing in the log ---------------------------------------------------------------


def test_nothing_about_an_action_is_logged(owner, group, owner_client, hooks, caplog):
    ids = [new_id() for _ in range(6)]
    tokens = [str(item) for item in ids] + [target_of(group), owner.username, owner.email]

    with caplog.at_level(logging.DEBUG):
        logging.getLogger("offline.control").warning("sentinel-record")  # proves the capture works
        send(owner_client, group, "network")
        send(owner_client, group, "a", action_id=ids[0], ago=HOUR)
        send(owner_client, group, "a", action_id=ids[0], ago=HOUR)
        send(owner_client, group, "b", action_id=ids[1], ago=2 * HOUR)
        send(owner_client, group, "c", action_id=ids[2], ago=40 * DAY)
        hooks.in_check = raising(PermissionDenied)
        send(owner_client, group, "d", action_id=ids[3])
        hooks.in_check = raising(Http404)
        send(owner_client, group, "e", action_id=ids[4])
        hooks.in_check = raising(RuntimeError)
        with pytest.raises(RuntimeError):
            send(owner_client, group, "f", action_id=ids[5])

    skipped = {"exc_info", "exc_text", "stack_info"}  # a traceback quotes source, not data
    logged = "\n".join(
        record.getMessage() + repr({key: value for key, value in vars(record).items() if key not in skipped})
        for record in caplog.records
    )
    assert "sentinel-record" in logged
    for token in tokens:
        assert token not in logged
