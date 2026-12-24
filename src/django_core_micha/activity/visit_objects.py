"""Comparing objects and the numbers of one object (DCM-ACT-2, F08 and F09).

For every object two numbers: how many people opened it, and how many of the
expected people never did. The app says who is expected. The ids are only
compared inside this module; nothing that names or lists a person is returned.

The number of database queries does not depend on the number of objects: the
policy is asked once for the list and once for the expected people, and the rest
is one query per table.
"""

from __future__ import annotations

from collections import defaultdict

from django.db.models import Count, Min

from .models import ActivityObjectFinal, ActivityOpening, ActivityVisit
from .services import ActivityPermissionDenied
from .visit_access import declared_areas, policy_method, require_visit_reader, resolve_scope_type


def never_opened_counts(
    *, app_key: str, content_type, opened_by_object: dict[str, set[str]]
) -> dict[str, int] | None:
    """Per object the expected people who are not in its set of openers.

    `None` when the app does not say who is expected. The policy is asked once
    for all the objects.
    """
    try:
        expected_people = policy_method(app_key, "expected_people")
    except ActivityPermissionDenied:
        return None
    expected = expected_people(app_key=app_key, content_type=content_type, object_ids=sorted(opened_by_object))
    expected = {str(key): value for key, value in (expected or {}).items()}
    return {
        object_id: len({str(person) for person in expected.get(object_id) or ()} - openers)
        for object_id, openers in opened_by_object.items()
    }


def _openers(app_key: str, content_type, object_ids: list[str]) -> dict[str, set[str]]:
    openers: dict[str, set[str]] = {object_id: set() for object_id in object_ids}
    rows = ActivityOpening.objects.filter(
        app_key=app_key, content_type=content_type, object_id__in=object_ids
    ).values_list("object_id", "user_id")
    for object_id, user_id in rows:
        openers[object_id].add(str(user_id))
    return openers


def compare_objects(*, actor, app_key: str, content_type_label: str) -> dict:
    """Opened and never-opened numbers for every object the reader may see."""
    list_objects = policy_method(app_key, "readable_visit_objects")
    content_type = resolve_scope_type(content_type_label)
    object_ids = list(
        dict.fromkeys(str(item) for item in (list_objects(actor=actor, app_key=app_key, content_type=content_type) or ()))
    )
    if not object_ids:
        return {"objects": []}

    fixed = {
        row.object_id: row
        for row in ActivityObjectFinal.objects.filter(
            app_key=app_key, content_type=content_type, object_id__in=object_ids
        )
    }
    open_ids = [object_id for object_id in object_ids if object_id not in fixed]
    openers = _openers(app_key, content_type, open_ids) if open_ids else {}
    never = (
        never_opened_counts(app_key=app_key, content_type=content_type, opened_by_object=openers)
        if open_ids
        else {}
    )
    objects = []
    for object_id in object_ids:
        if object_id in fixed:
            opened, never_opened = fixed[object_id].opened_people, fixed[object_id].never_opened_people
        else:
            opened = len(openers[object_id])
            never_opened = never.get(object_id) if never is not None else None
        objects.append(
            {
                "object_id": object_id,
                "opened_people": opened,
                "never_opened_people": never_opened,
                "final": object_id in fixed,
            }
        )
    return {"objects": objects}


def object_numbers(*, actor, app_key: str, content_type_label: str, object_id) -> dict:
    """Opened, never opened and the areas of one object, for the time people are still known."""
    content_type, object_id = require_visit_reader(
        actor=actor, app_key=app_key, content_type_label=content_type_label, object_id=object_id
    )
    fixed = ActivityObjectFinal.objects.filter(
        app_key=app_key, content_type=content_type, object_id=object_id
    ).first()
    if fixed is not None:
        opened, never_opened, first_opened_on = fixed.opened_people, fixed.never_opened_people, None
    else:
        openers = _openers(app_key, content_type, [object_id])
        opened = len(openers[object_id])
        never = never_opened_counts(app_key=app_key, content_type=content_type, opened_by_object=openers)
        never_opened = never[object_id] if never is not None else None
        first_opened_on = ActivityOpening.objects.filter(
            app_key=app_key, content_type=content_type, object_id=object_id
        ).aggregate(v=Min("first_day"))["v"]

    visits = ActivityVisit.objects.filter(app_key=app_key, content_type=content_type, object_id=object_id)
    people_by_area = defaultdict(
        int,
        {row["area"]: row["n"] for row in visits.values("area").annotate(n=Count("user", distinct=True))},
    )
    known_since = visits.aggregate(v=Min("day"))["v"]
    areas = [
        {"area": key, "name": name, "people": people_by_area[key]}
        for key, name in declared_areas(app_key, required=False).items()
    ]
    areas.sort(key=lambda row: (-row["people"], row["area"]))
    return {
        "final": fixed is not None,
        "opened_people": opened,
        "never_opened_people": never_opened,
        "first_opened_on": first_opened_on.isoformat() if first_opened_on else None,
        "areas": areas,
        "areas_known_since": known_since.isoformat() if known_since else None,
    }
