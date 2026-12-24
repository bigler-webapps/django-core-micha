"""Recording that a person opened an area (DCM-ACT-2, F01 to F05)."""

import re
import threading
from pathlib import Path
from unittest import mock

import pytest
from django.contrib.contenttypes.models import ContentType
from django.db import models as dj_models
from django.db import connection
from django.utils import timezone

import django_core_micha
from django_core_micha.activity.models import (
    ActivityObjectFinal,
    ActivityOpening,
    ActivityVisit,
    ActivityVisitSum,
)
from django_core_micha.activity import visit_recording, visit_views
from django_core_micha.activity.visit_views import DEFAULT_VISIT_RATE
from django_core_micha.activity.tests.visit_support import (  # noqa: F401 - fixtures
    APP_KEY,
    WIDGET,
    LegacyPolicy,
    Only,
    api,
    app_settings,
    frozen,
    people,
    policy,
    post_visit,
    read,
    register,
    widget,
)
from tests.testapp.models import Gadget, Widget

NOT_FOUND = {"detail": "Not found."}
pytestmark = pytest.mark.django_db


def _days():
    return sorted(ActivityVisit.objects.values_list("day", flat=True))


# -- F01: what is recorded ---------------------------------------------------


def test_a_visit_stores_person_day_scope_and_area(policy, widget):
    (user,) = people(1)
    response = post_visit(api(user), widget, "participants", on="2026-12-24")
    assert response.status_code == 204
    (row,) = ActivityVisit.objects.all()
    assert (row.user, str(row.day), row.app_key, row.area) == (user, "2026-12-24", APP_KEY, "participants")
    assert (row.content_type.model_class(), row.object_id) == (Widget, str(widget.pk))


def test_nothing_but_person_day_scope_and_area_can_be_stored():
    assert {f.name for f in ActivityVisit._meta.get_fields()} == {
        "id", "app_key", "content_type", "object_id", "area", "day", "user",
    }
    forbidden = (
        dj_models.DateTimeField, dj_models.TimeField, dj_models.DurationField,
        dj_models.GenericIPAddressField, dj_models.TextField, dj_models.JSONField,
    )
    for model in (ActivityVisit, ActivityOpening, ActivityVisitSum, ActivityObjectFinal):
        assert not [f.name for f in model._meta.get_fields() if isinstance(f, forbidden)], model


def test_repeating_a_visit_changes_nothing_and_is_no_error(policy, widget):
    (user,) = people(1)
    client = api(user)
    codes = [post_visit(client, widget, "program", on="2026-12-24").status_code for _ in range(3)]
    assert codes == [204, 204, 204]
    assert ActivityVisit.objects.count() == 1
    assert ActivityOpening.objects.count() == 1


def test_a_second_area_and_a_second_day_are_separate_rows_but_one_opening(policy, widget):
    (user,) = people(1)
    client = api(user)
    post_visit(client, widget, "program", on="2026-12-23")
    post_visit(client, widget, "participants", on="2026-12-23")
    post_visit(client, widget, "program", on="2026-12-24")
    rows = {(str(day), area) for day, area in ActivityVisit.objects.values_list("day", "area")}
    assert rows == {("2026-12-23", "program"), ("2026-12-23", "participants"), ("2026-12-24", "program")}
    assert ActivityVisit.objects.count() == 3
    (opening,) = ActivityOpening.objects.all()
    assert str(opening.first_day) == "2026-12-23"


@pytest.mark.django_db(transaction=True)
def test_two_calls_at_once_store_one_row(policy, widget, caplog):
    (user,) = people(1)
    start = threading.Barrier(6)
    at_insert = threading.Barrier(6, timeout=30)  # every thread is inside its transaction, just before the insert
    codes = []
    real = visit_recording._without_fixed

    def meet_before_insert(app_key, scopes):
        found = real(app_key, scopes)
        at_insert.wait()
        return found

    def call():
        try:
            start.wait()
            codes.append(post_visit(api(user), widget, "program").status_code)
        finally:
            connection.close()

    with frozen("2026-12-24"), mock.patch.object(visit_recording, "_without_fixed", meet_before_insert):
        threads = [threading.Thread(target=call) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    assert at_insert.n_waiting == 0 and not at_insert.broken
    assert codes == [204] * 6
    # A database error is swallowed by the recording; only the log tells that an insert failed.
    assert not [record for record in caplog.records if "not stored" in record.getMessage()]
    assert ActivityVisit.objects.count() == 1
    assert ActivityOpening.objects.count() == 1


# -- F02: only known areas ---------------------------------------------------


@pytest.mark.parametrize("area", ["unknown", "PROGRAM", "program ", "", "x" * 65, "<b>Programme</b>"])
def test_an_area_the_app_did_not_declare_is_refused_and_not_stored(policy, widget, area):
    (user,) = people(1)
    response = post_visit(api(user), widget, area, on="2026-12-24")
    assert response.status_code == 400
    assert not ActivityVisit.objects.exists()
    assert not ActivityOpening.objects.exists()


def test_a_refused_person_learns_nothing_about_areas(policy, widget):
    (user,) = people(1)
    policy.recorders = set()
    response = post_visit(api(user), widget, "not-an-area", on="2026-12-24")
    assert (response.status_code, response.json()) == (404, NOT_FOUND)


def test_the_name_of_an_area_is_the_one_of_the_app_never_text_of_the_call(policy, widget):
    (user,) = people(1)
    client = api(user)
    response = post_visit(client, widget, "program", on="2026-12-24", name="Hacked", area_name="Hacked", title="Hacked")
    assert response.status_code == 204
    for row in ActivityVisit.objects.values():
        assert "Hacked" not in repr(row)
    areas = read(client, "areas", widget, on="2026-12-24", days=7).json()["areas"]
    assert {row["area"]: row["name"] for row in areas} == {
        "program": "Programme", "participants": "Participants", "documents": "Documents",
    }


@pytest.mark.parametrize("body", [{"area": None}, {"object_id": "9" * 65}, {"object_id": ""}, {"app_key": ""}, {"object_id": "a\x00b"}])
def test_a_missing_or_malformed_field_is_a_400_and_stores_nothing(policy, widget, body):
    (user,) = people(1)
    payload = {"app_key": APP_KEY, "content_type": WIDGET, "object_id": str(widget.pk), "area": "program", **body}
    response = api(user).post("/activity/visits/", payload, format="json")
    assert response.status_code == 400
    assert not ActivityVisit.objects.exists()


# -- F03: one visit, several scopes ------------------------------------------


def test_a_visit_counts_for_the_scopes_the_server_names(policy, widget):
    (user,) = people(1)
    other = Widget.objects.create(name="Scope B")
    gadget_type = ContentType.objects.get_for_model(Gadget)
    policy.extra_scopes = [(WIDGET, str(other.pk)), (gadget_type, "7"), (WIDGET, str(widget.pk))]
    client = api(user)
    assert post_visit(client, widget, "program", on="2026-12-24").status_code == 204
    assert post_visit(client, widget, "program", on="2026-12-24").status_code == 204
    assert post_visit(client, widget, "participants", on="2026-12-24").status_code == 204
    scopes = sorted(ActivityVisit.objects.filter(area="program").values_list("content_type__model", "object_id"))
    assert scopes == sorted([("widget", str(widget.pk)), ("widget", str(other.pk)), ("gadget", "7")])
    assert ActivityVisit.objects.filter(area="participants").count() == 3
    assert ActivityOpening.objects.count() == 3


def test_an_added_scope_the_person_may_not_be_in_is_skipped(policy, widget):
    (user,) = people(1)
    other = Widget.objects.create(name="Scope B")
    policy.extra_scopes = [(WIDGET, str(other.pk))]
    policy.refused_scopes = {str(other.pk)}
    assert post_visit(api(user), widget, "program", on="2026-12-24").status_code == 204
    assert list(ActivityVisit.objects.values_list("object_id", flat=True)) == [str(widget.pk)]


def test_without_visit_scopes_a_visit_counts_for_the_named_scope_only(policy, register, widget):
    (user,) = people(1)
    policy.extra_scopes = [(WIDGET, "1")]
    register(Only(policy, "visit_areas", "can_record_visit"))
    assert post_visit(api(user), widget, "program", on="2026-12-24").status_code == 204
    assert list(ActivityVisit.objects.values_list("object_id", flat=True)) == [str(widget.pk)]


def test_the_browser_cannot_name_further_scopes(policy, widget):
    (user,) = people(1)
    other = Widget.objects.create(name="Scope B")
    claims = {
        "scopes": [{"content_type": WIDGET, "object_id": str(other.pk)}],
        "extra_scopes": [str(other.pk)],
        "object_ids": [str(widget.pk), str(other.pk)],
        "content_types": [WIDGET],
    }
    assert post_visit(api(user), widget, "program", on="2026-12-24", **claims).status_code == 204
    assert list(ActivityVisit.objects.values_list("object_id", flat=True)) == [str(widget.pk)]
    # Two objects in the one field of the browser are no scope at all.
    body = {"app_key": APP_KEY, "content_type": WIDGET, "object_id": [widget.pk, other.pk], "area": "program"}
    response = api(user).post("/activity/visits/", body, format="json")
    assert response.status_code == 400
    assert ActivityVisit.objects.count() == 1


# -- F04: who is recorded ----------------------------------------------------


def test_a_visitor_who_is_not_signed_in_is_not_recorded(policy, widget):
    response = post_visit(api(), widget, "program", on="2026-12-24")
    assert response.status_code in (401, 403)
    assert not ActivityVisit.objects.exists()


def test_only_people_the_policy_allows_in_that_scope_are_recorded(policy, widget):
    allowed, refused = people(2)
    policy.recorders = {allowed.pk}
    assert post_visit(api(allowed), widget, "program", on="2026-12-24").status_code == 204
    assert post_visit(api(refused), widget, "program", on="2026-12-24").status_code == 404
    assert list(ActivityVisit.objects.values_list("user_id", flat=True)) == [allowed.pk]


def test_nothing_is_recorded_while_a_person_looks_at_the_app_as_another_person(policy, widget):
    (user,) = people(1)
    response = post_visit(api(user), widget, "program", on="2026-12-24", headers={"HTTP_X_ACT_AS": "1"})
    assert response.status_code == 204
    assert not ActivityVisit.objects.exists()
    assert not ActivityOpening.objects.exists()
    assert post_visit(api(user), widget, "program", on="2026-12-24").status_code == 204
    assert ActivityVisit.objects.count() == 1


def test_a_policy_that_does_not_speak_of_impersonation_records_everybody(policy, register, widget):
    (user,) = people(1)
    register(Only(policy, "visit_areas", "can_record_visit"))
    post_visit(api(user), widget, "program", on="2026-12-24", headers={"HTTP_X_ACT_AS": "1"})
    assert ActivityVisit.objects.count() == 1


def test_the_number_of_calls_per_person_is_limited(policy, widget, settings):
    settings.REST_FRAMEWORK = {"DEFAULT_THROTTLE_RATES": {"activity_visit": "2/hour"}}
    first, second = people(2)
    client = api(first)
    assert [post_visit(client, widget, a, on="2026-12-24").status_code for a in ("program", "participants")] == [204, 204]
    assert post_visit(client, widget, "documents", on="2026-12-24").status_code == 429
    assert not ActivityVisit.objects.filter(area="documents").exists()
    assert post_visit(api(second), widget, "documents", on="2026-12-24").status_code == 204


def test_the_default_limit_is_600_an_hour():
    # Read, not imported: `settings_base` refuses to load outside a configured app.
    source = (Path(django_core_micha.__file__).parent / "settings" / "settings_base.py").read_text(encoding="utf-8")

    assert re.findall(r'"activity_visit":\s*"([^"]+)"', source) == ["600/hour"]
    assert DEFAULT_VISIT_RATE == "600/hour"


def test_the_limit_applies_the_default_rate_when_an_app_sets_no_rate(policy, widget, settings):
    settings.REST_FRAMEWORK = {"DEFAULT_THROTTLE_RATES": {}}
    with mock.patch.object(visit_views, "DEFAULT_VISIT_RATE", "3/hour"):
        (user,) = people(1)
        client = api(user)
        codes = [client.post("/activity/visits/", {}, format="json").status_code for _ in range(4)]
    assert codes == [400, 400, 400, 429]


@pytest.mark.parametrize(
    "keep",
    [(), ("visit_areas",), ("can_record_visit",), ("can_record_visit", "visit_scopes", "is_impersonating")],
    ids=["nothing", "areas-only", "right-only", "right-without-areas"],
)
def test_a_policy_without_the_new_rights_refuses_like_something_that_does_not_exist(policy, register, widget, keep):
    (user,) = people(1)
    register(Only(policy, *keep))
    response = post_visit(api(user), widget, "program", on="2026-12-24")
    assert (response.status_code, response.json()) == (404, NOT_FOUND)
    assert not ActivityVisit.objects.exists()


def test_every_refusal_looks_the_same(policy, register, widget):
    (user,) = people(1)
    answers = []
    register(LegacyPolicy())
    answers.append(post_visit(api(user), widget, "program", on="2026-12-24"))
    answers.append(post_visit(api(user), widget, "program", app_key="never-registered", on="2026-12-24"))
    register(policy)
    answers.append(post_visit(api(user), widget, "program", content_type="nowhere.nothing", on="2026-12-24"))
    policy.recorders = set()
    answers.append(post_visit(api(user), widget, "program", on="2026-12-24"))
    assert {(r.status_code, repr(r.json())) for r in answers} == {(404, repr(NOT_FOUND))}
    assert not ActivityVisit.objects.exists()


# -- F05: the day follows the time zone of the app ---------------------------

INSTANTS = [
    ("2026-01-14T22:59:59Z", "2026-01-14"),
    ("2026-01-14T23:00:00Z", "2026-01-15"),
    ("2026-06-14T21:59:59Z", "2026-06-14"),
    ("2026-06-14T22:00:00Z", "2026-06-15"),
    ("2026-03-28T22:59:59Z", "2026-03-28"),
    ("2026-03-28T23:00:00Z", "2026-03-29"),
    ("2026-03-29T01:00:00Z", "2026-03-29"),
    ("2026-03-29T21:59:59Z", "2026-03-29"),
    ("2026-03-29T22:00:00Z", "2026-03-30"),
    ("2026-10-24T21:59:59Z", "2026-10-24"),
    ("2026-10-24T22:00:00Z", "2026-10-25"),
    ("2026-10-25T00:30:00Z", "2026-10-25"),
    ("2026-10-25T01:30:00Z", "2026-10-25"),
    ("2026-10-25T22:59:59Z", "2026-10-25"),
    ("2026-10-25T23:00:00Z", "2026-10-26"),
]


@pytest.mark.parametrize(("instant", "day"), INSTANTS)
def test_the_day_is_the_calendar_day_in_the_zone_of_the_app(policy, widget, instant, day):
    (user,) = people(1)
    assert post_visit(api(user), widget, "program", on=instant).status_code == 204
    assert [str(d) for d in _days()] == [day]


@pytest.mark.parametrize(
    ("first", "last"),
    [
        ("2026-03-28T23:00:00Z", "2026-03-29T21:59:59Z"),
        ("2026-10-24T22:00:00Z", "2026-10-25T22:59:59Z"),
        ("2026-10-25T00:30:00Z", "2026-10-25T01:30:00Z"),
    ],
    ids=["day-of-23-hours", "day-of-25-hours", "the-repeated-hour"],
)
def test_the_change_of_the_clock_neither_splits_nor_merges_a_day(policy, widget, first, last):
    (user,) = people(1)
    post_visit(api(user), widget, "program", on=first)
    post_visit(api(user), widget, "program", on=last)
    assert ActivityVisit.objects.count() == 1


def test_the_zone_of_the_request_does_not_move_the_day(policy, widget):
    (user,) = people(1)
    timezone.activate("Pacific/Kiritimati")
    try:
        post_visit(api(user), widget, "program", on="2026-01-14T12:00:00Z")
    finally:
        timezone.deactivate()
    assert [str(d) for d in _days()] == ["2026-01-14"]


def test_the_day_follows_the_zone_the_app_sets(policy, widget, settings):
    settings.TIME_ZONE = "Pacific/Auckland"
    (user,) = people(1)
    post_visit(api(user), widget, "program", on="2026-01-14T12:00:00Z")
    assert [str(d) for d in _days()] == ["2026-01-15"]
