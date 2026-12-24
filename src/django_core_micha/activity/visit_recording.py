"""Recording that a signed-in person opened an area (DCM-ACT-2, F01 to F04).

The browser names one scope and one area. Which scopes the visit counts for is
decided on the server by the policy, so the browser can never name further ones.
The write is one short `INSERT ... ON CONFLICT DO NOTHING` per table and never
fails the caller: a database error is logged without any person and swallowed.
"""

from __future__ import annotations

import logging

from django.contrib.contenttypes.models import ContentType
from django.db import DatabaseError, transaction
from django.db.models import Q

from .models import ActivityObjectFinal, ActivityOpening, ActivityVisit
from .policy import find_activity_policy
from .services import ActivityPermissionDenied, ActivityValidationError
from .visit_access import clean_object_id, declared_areas, policy_method, resolve_scope_type
from .visit_days import app_today

logger = logging.getLogger(__name__)


def _scope_pair(entry) -> tuple[ContentType, str]:
    content_type, object_id = entry
    if not isinstance(content_type, ContentType):
        content_type = resolve_scope_type(str(content_type))
    return content_type, clean_object_id(object_id)


def _counted_scopes(*, actor, app_key, content_type, object_id, area) -> list[tuple[ContentType, str]]:
    """The named scope first, then the scopes the policy adds; each one the person may be in."""
    can_record = policy_method(app_key, "can_record_visit")
    policy = find_activity_policy(app_key)
    named = (content_type, object_id)
    scopes_for = getattr(policy, "visit_scopes", None)
    if callable(scopes_for):
        entries = scopes_for(
            actor=actor, app_key=app_key, content_type=content_type, object_id=object_id, area=area
        )
        candidates = [_scope_pair(entry) for entry in entries or ()]
    else:
        candidates = [named]
    scopes: list[tuple[ContentType, str]] = []
    for scope in candidates:
        if scope in scopes:
            continue
        if scope == named or can_record(
            actor=actor, app_key=app_key, content_type=scope[0], object_id=scope[1]
        ):
            scopes.append(scope)
    return scopes


def _without_fixed(app_key: str, scopes: list[tuple[ContentType, str]]) -> list[tuple[ContentType, str]]:
    """Scopes whose two numbers are not fixed yet: only these take a new opening row."""
    if not scopes:
        return scopes
    match = Q()
    for content_type, object_id in scopes:
        match |= Q(content_type=content_type, object_id=object_id)
    fixed = set(
        ActivityObjectFinal.objects.filter(match, app_key=app_key).values_list("content_type_id", "object_id")
    )
    return [scope for scope in scopes if (scope[0].pk, scope[1]) not in fixed]


def record_visit(*, actor, app_key: str, content_type_label: str, object_id, area: str, request=None) -> bool:
    """Record that `actor` opened `area` in the named scope (and the scopes the policy adds).

    Returns True when a write was attempted, False when nothing is recorded on
    purpose (the person looks at the app as another person, or no scope is left).
    A scope whose two numbers are fixed still takes its visit rows (the counting
    over time goes on) but no new opening row. A refusal raises `ActivityPermissionDenied` (policy, scope), an unknown area
    or a malformed id raises `ActivityValidationError`; neither stores anything.
    """
    object_id = clean_object_id(object_id)
    can_record = policy_method(app_key, "can_record_visit")
    areas = declared_areas(app_key)
    content_type = resolve_scope_type(content_type_label)
    if not can_record(actor=actor, app_key=app_key, content_type=content_type, object_id=object_id):
        raise ActivityPermissionDenied("Not permitted to record a visit for this scope.")
    if not isinstance(area, str) or area not in areas:
        raise ActivityValidationError("Unknown area.")

    impersonating = getattr(find_activity_policy(app_key), "is_impersonating", None)
    if request is not None and callable(impersonating) and impersonating(request=request):
        return False

    scopes = _counted_scopes(
        actor=actor, app_key=app_key, content_type=content_type, object_id=object_id, area=area
    )
    if not scopes:
        return False

    day = app_today()
    visits = [
        ActivityVisit(app_key=app_key, content_type=ct, object_id=oid, area=area, day=day, user=actor)
        for ct, oid in scopes
    ]
    try:
        with transaction.atomic():
            openings = [
                ActivityOpening(app_key=app_key, content_type=ct, object_id=oid, user=actor, first_day=day)
                for ct, oid in _without_fixed(app_key, scopes)
            ]
            ActivityVisit.objects.bulk_create(visits, ignore_conflicts=True)
            ActivityOpening.objects.bulk_create(openings, ignore_conflicts=True)
    except DatabaseError as exc:
        # The text of a database error can quote the row; log the class only.
        logger.warning("Activity visit not stored for app %s (%s).", app_key, type(exc).__name__)
    return True
