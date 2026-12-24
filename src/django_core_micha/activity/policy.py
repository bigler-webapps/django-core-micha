"""Consumer-supplied authorization hook for activity (recording and reading).

dcm must never learn what a scope object *is* or what "may manage this scope"
means for a given consumer (that is exactly the domain knowledge this WO forbids
dcm from acquiring) — so, mirroring messaging's `MessagingPolicy` pattern
(django_core_micha.messaging.policy), both decisions are delegated to a
per-app-registered policy object:

- `can_read_activity` gates the query view (per-user presence is a privacy
  surface).
- `can_record_activity` gates the ping endpoint: presence is recorded only for
  a scope the app registered a policy for, and only when the policy allows the
  acting user to be present in that scope. Without this gate any authenticated
  user could write presence rows for arbitrary (app_key, scope) pairs.

Fails CLOSED: `get_activity_policy` raises `LookupError` for an unregistered
app_key. Both the query and the ping path treat that as a denial (surfaced as
404 so a denial never confirms whether the scope exists), never as an implicit
"allow" — do not default this open. A registered policy that does not implement
`can_record_activity` also denies recording.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Protocol, TypeAlias

from django.contrib.auth import get_user_model

User: TypeAlias = type(get_user_model())


class ActivityPolicy(Protocol):
    def can_read_activity(self, *, actor: User, app_key: str, content_type, object_id: str) -> bool: ...

    def can_record_activity(self, *, actor: User, app_key: str, content_type, object_id: str) -> bool: ...


class VisitPolicy(Protocol):
    """The optional methods for counting people per area (DCM-ACT-2).

    Every method is optional. A policy without one keeps working for `ping/` and
    `query/`; the feature that needs the missing method is refused (404 for the
    browser, `ActivityPermissionDenied` for server code). The methods that are
    needed per feature are listed in `docs/design/activity.md`. Not one of them
    may return or log a person to a reader.
    """

    # Recording
    def visit_areas(self, *, app_key: str) -> Mapping[str, str]: ...

    def can_record_visit(self, *, actor: User, app_key: str, content_type, object_id: str) -> bool: ...

    def visit_scopes(
        self, *, actor: User, app_key: str, content_type, object_id: str, area: str
    ) -> Iterable[tuple[object, str]]: ...

    def is_impersonating(self, *, request) -> bool: ...

    # Reading
    def can_read_visits(self, *, actor: User, app_key: str, content_type, object_id: str) -> bool: ...

    def readable_visit_objects(self, *, actor: User, app_key: str, content_type) -> Iterable[str]: ...

    def expected_people(
        self, *, app_key: str, content_type, object_ids: Sequence[str]
    ) -> Mapping[str, Iterable[object]]: ...

    # Forgetting
    def visit_retention_days(self, *, app_key: str) -> int: ...

    def ended_objects(self, *, app_key: str, content_type, object_ids: Sequence[str]) -> Iterable[str]: ...


_POLICIES: dict[str, ActivityPolicy] = {}


def register_activity_policy(app_key: str, policy: ActivityPolicy) -> None:
    """Register exactly one policy for an app key.

    Replacing a policy at runtime would make authorization non-deterministic, so
    only re-registering the same object (useful for idempotent AppConfig.ready)
    is allowed.
    """
    if not isinstance(app_key, str) or not app_key.strip():
        raise ValueError("Activity app keys must be non-empty strings.")
    existing = _POLICIES.get(app_key)
    if existing is not None and existing is not policy:
        raise ValueError(f"An activity policy is already registered for {app_key!r}.")
    _POLICIES[app_key] = policy


def unregister_activity_policy(app_key: str) -> None:
    """Test-only cleanup helper."""
    _POLICIES.pop(app_key, None)


def find_activity_policy(app_key: str) -> ActivityPolicy | None:
    """Like `get_activity_policy`, but None for an unregistered app key."""
    return _POLICIES.get(app_key)


def get_activity_policy(app_key: str) -> ActivityPolicy:
    try:
        return _POLICIES[app_key]
    except KeyError as exc:
        raise LookupError(f"No activity policy is registered for {app_key!r}.") from exc
