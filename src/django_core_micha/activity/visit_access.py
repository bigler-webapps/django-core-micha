"""Policy access shared by the visit recording, the readers and the nightly command.

Everything here fails closed: an unregistered app, a policy without the needed
method, an unknown content type and a refusal all raise `ActivityPermissionDenied`,
which the views turn into a 404 so that a refusal looks like something that does
not exist.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable

from django.contrib.contenttypes.models import ContentType
from rest_framework.exceptions import NotFound, ValidationError

from .policy import find_activity_policy
from .services import ActivityPermissionDenied, ActivityValidationError, _resolve_content_type
from .visit_days import retention_cutoff

MAX_KEY_LENGTH = 64


def policy_method(app_key: str, name: str) -> Callable:
    policy = find_activity_policy(app_key)
    method = getattr(policy, name, None) if policy is not None else None
    if not callable(method):
        raise ActivityPermissionDenied(f"The activity policy of {app_key!r} does not declare {name}.")
    return method


def resolve_scope_type(content_type_label: str) -> ContentType:
    """An unknown content type is a refusal, not a validation error (nothing to probe)."""
    try:
        return _resolve_content_type(content_type_label=content_type_label)
    except ActivityValidationError as exc:
        raise ActivityPermissionDenied("Unknown scope.") from exc


def clean_object_id(object_id) -> str:
    value = str(object_id)
    # PostgreSQL rejects NUL in a string; refuse it here instead of failing in a query.
    if not value or len(value) > MAX_KEY_LENGTH or "\x00" in value:
        raise ActivityValidationError("object_id must be 1 to 64 characters.")
    return value


def require_visit_reader(*, actor, app_key: str, content_type_label: str, object_id) -> tuple[ContentType, str]:
    """The right to read the numbers of one scope; off unless the policy declares it."""
    object_id = clean_object_id(object_id)
    can_read = policy_method(app_key, "can_read_visits")
    content_type = resolve_scope_type(content_type_label)
    if not can_read(actor=actor, app_key=app_key, content_type=content_type, object_id=object_id):
        raise ActivityPermissionDenied("Not permitted to read visits for this scope.")
    return content_type, object_id


def declared_areas(app_key: str, *, required: bool = True) -> dict[str, str]:
    """Area key -> display name, as the app declares them. Keys too long to store are dropped.

    Recording needs the declaration (`required`); a reader of a policy without
    one simply sees no areas.
    """
    try:
        method = policy_method(app_key, "visit_areas")
    except ActivityPermissionDenied:
        if required:
            raise
        return {}
    mapping = method(app_key=app_key) or {}
    return {
        key: str(name)
        for key, name in mapping.items()
        if isinstance(key, str) and key and len(key) <= MAX_KEY_LENGTH
    }


def retention_cutoff_for(app_key: str, today: datetime.date) -> datetime.date:
    """The first day whose rows are still held (the app may have chosen fewer days)."""
    policy = find_activity_policy(app_key)
    method = getattr(policy, "visit_retention_days", None) if policy is not None else None
    app_days = method(app_key=app_key) if callable(method) else None
    return retention_cutoff(today=today, app_days=app_days)


def translate_service_errors(call):
    """Run `call`; a refusal becomes a 404, a malformed request a 400."""
    try:
        return call()
    except ActivityPermissionDenied as exc:
        raise NotFound() from exc
    except ActivityValidationError as exc:
        raise ValidationError({"detail": str(exc)}) from exc
