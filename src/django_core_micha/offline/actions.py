"""Apply an action from a device once and in order (DCM-PWA-1, F04 to F08).

An app's own DRF view calls `run_action(request, *, target, check, apply)`:

- `target` names what the call changes (at most 200 characters), for example
  `"pack-tick:12:7"`.
- `check()` is the app's lookup and permission check; `apply(checked)` makes the
  change. The core never skips or replaces the check: it runs at the moment of
  sending, on every first call that is not older than 30 days (those are refused
  without it), before the core tells anything about the target.

A call with the header `X-Action-Id` is a device action (it also needs
`X-Action-Time` and `X-Device-Time`). It answers HTTP 200 with
`{"answer": "applied" | "overtaken" | "refused" | "gone", "repeated": bool}`.
Claiming the id (a unique row per person and id) and the change happen in one
transaction, so both are kept or neither, and a second call with the same id at
the same moment waits for the first and then answers `repeated`.

A call without the header is an ordinary change with a network: it is applied in
one transaction and the target is noted as changed now, so an older device
action on the same target is answered `overtaken` later.

Nothing about an action (person, id, target, answer) is written to a log.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone as dt_timezone

from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import (
    NotAuthenticated,
    NotFound,
    Throttled,
    ValidationError,
)
from rest_framework.exceptions import PermissionDenied as DrfPermissionDenied
from rest_framework.response import Response

from django_core_micha.auth.throttles import DeviceActionThrottle

from .models import RETENTION_DAYS, TARGET_MAX_LENGTH, DeviceAction, TargetChange

ACTION_ID_HEADER = "X-Action-Id"
ACTION_TIME_HEADER = "X-Action-Time"
DEVICE_TIME_HEADER = "X-Device-Time"

_ANSWER = DeviceAction.Answer
# Below every time an action can carry (older ones are refused), so a row that
# only exists to be locked never makes an action overtaken.
_NEVER = datetime(1970, 1, 1, tzinfo=dt_timezone.utc)
# A device further behind than this is refused as too old in any case.
_MAX_ELAPSED = timedelta(days=3650)


class _HandBack(Exception):
    """Carries an error response of `apply` out of the transaction, which it rolls back."""

    def __init__(self, response):
        super().__init__()
        self.response = response


def note_change(target: str) -> None:
    """Note that `target` was changed now by something that has no request at hand."""
    _check_target(target)
    with transaction.atomic():
        _advance(_locked_target(target), timezone.now())


def run_action(request, *, target: str, check, apply):
    """Run the app's change as an ordinary call or as a device action; see the module text."""
    _check_target(target)
    if ACTION_ID_HEADER not in request.headers:
        return _run_with_network(target, check, apply)
    return _run_device_action(request, target, check, apply)


def _check_target(target) -> None:
    if not isinstance(target, str) or not 0 < len(target) <= TARGET_MAX_LENGTH:
        raise ValueError(f"target must be a string of 1 to {TARGET_MAX_LENGTH} characters.")


def _is_error_response(result) -> bool:
    return getattr(result, "status_code", 200) >= 400


def _locked_target(target: str) -> TargetChange:
    """The row of `target`, locked until the transaction ends, created if missing.

    The row is looked up and locked first and inserted only when it is missing;
    the insert waits for a concurrent insert of the same target to finish, so
    changes to one target are applied one after the other. The loop goes on until
    the row is locked: the nightly cleanup can delete it between the insert and
    the lock, and a missing row is never taken for a missing target.
    """
    while True:
        change = TargetChange.objects.select_for_update().filter(target=target).first()
        if change is not None:
            return change
        TargetChange.objects.bulk_create(
            [TargetChange(target=target, changed_at=_NEVER)], ignore_conflicts=True
        )


def _advance(change: TargetChange, at: datetime) -> None:
    if change.changed_at < at:
        change.changed_at = at
        change.save(update_fields=["changed_at"])


def _run_with_network(target, check, apply):
    with transaction.atomic():
        change = _locked_target(target)
        result = apply(check())
        if _is_error_response(result):
            transaction.set_rollback(True)  # nothing is kept and nothing is noted
        else:
            _advance(change, timezone.now())
    return result


def _run_device_action(request, target, check, apply):
    user = request.user
    if not user.is_authenticated:
        raise NotAuthenticated()
    _throttle(request)
    action_id = _header_uuid(request)
    action_time = _header_time(request, ACTION_TIME_HEADER)
    device_time = _header_time(request, DEVICE_TIME_HEADER)
    now = timezone.now()
    happened_at = _corrected_time(action_time, device_time, now)

    try:
        with transaction.atomic():
            earlier = DeviceAction.objects.filter(user_id=user.pk, action_id=action_id).first()
            if earlier is None:
                row = _claim(user.pk, action_id, target, happened_at)
                if row is not None:
                    answer = _decide(target, happened_at, now, check, apply).value
                    if answer != row.answer:
                        row.answer = answer
                        row.save(update_fields=["answer"])
                    return Response({"answer": answer, "repeated": False})
                earlier = DeviceAction.objects.get(user_id=user.pk, action_id=action_id)
            if earlier.target != target:
                raise ValidationError(
                    {ACTION_ID_HEADER: "This id belongs to an action on another target; use a new id."}
                )
            return Response({"answer": earlier.answer, "repeated": True})
    except _HandBack as handed:
        return handed.response


def _throttle(request) -> None:
    throttle = DeviceActionThrottle()
    view = (getattr(request, "parser_context", None) or {}).get("view")
    if not throttle.allow_request(request, view):
        raise Throttled(wait=throttle.wait())


def _header_uuid(request) -> uuid.UUID:
    try:
        return uuid.UUID(request.headers[ACTION_ID_HEADER].strip())
    except (ValueError, AttributeError) as exc:
        raise ValidationError({ACTION_ID_HEADER: "Must be a UUID."}) from exc


def _header_time(request, name: str) -> datetime:
    raw = request.headers.get(name)
    if raw is None:
        raise ValidationError({name: "This header is required for a device action."})
    try:
        value = parse_datetime(raw.strip())
    except ValueError:
        value = None
    if value is None or value.tzinfo is None:
        raise ValidationError({name: "Must be ISO 8601 with Z or an offset."})
    return value


def _corrected_time(action_time: datetime, device_time: datetime, now: datetime) -> datetime:
    """The time of the action by the server's clock, never later than `now`.

    The device says how long ago the person acted by its own clock; that
    difference is subtracted from the server's now. A device clock that is wrong
    by a constant offset cancels out; an action time after the device time is
    treated as happening now.
    """
    elapsed = min(max(device_time - action_time, timedelta(0)), _MAX_ELAPSED)
    return now - elapsed


def _claim(user_pk, action_id, target, happened_at) -> DeviceAction | None:
    """Insert the row that makes this id belong to this call; `None` if another call holds it.

    A concurrent insert of the same person and id waits for the first call to
    commit or roll back: after a rollback this call gets the row, after a commit
    the unique constraint refuses it.
    """
    try:
        with transaction.atomic():
            return DeviceAction.objects.create(
                user_id=user_pk,
                action_id=action_id,
                target=target,
                happened_at=happened_at,
                answer=_ANSWER.APPLIED,
            )
    except IntegrityError:
        return None


def _decide(target, happened_at, now, check, apply) -> DeviceAction.Answer:
    """Run the check and the change and say what happened.

    Only `applied` keeps writes: `refused`, `gone` and `overtaken` roll back
    everything `check` and `apply` wrote.
    """
    if happened_at < now - timedelta(days=RETENTION_DAYS):
        return _ANSWER.REFUSED
    try:
        with transaction.atomic():
            change = _locked_target(target)
            checked = check()
            if change.changed_at > happened_at:
                transaction.set_rollback(True)
                return _ANSWER.OVERTAKEN
            result = apply(checked)
            if _is_error_response(result):
                raise _HandBack(result)
            _advance(change, happened_at)
            return _ANSWER.APPLIED
    except (DjangoPermissionDenied, DrfPermissionDenied):
        return _ANSWER.REFUSED
    except (Http404, NotFound, ObjectDoesNotExist):
        return _ANSWER.GONE
