"""Numbers for a scope, areas, comparison, one object, never who, who reads (DCM-ACT-2, F06 to F10 and F15)."""

import datetime
import logging
from unittest import mock

import pytest
from django.core.management.base import CommandError
from django.db import DatabaseError, connection
from django.test.utils import CaptureQueriesContext

from django_core_micha.activity.models import ActivityOpening, ActivityVisit
from django_core_micha.activity.takeover import take_over_final_numbers, take_over_openings
from django_core_micha.activity.tests.visit_support import (  # noqa: F401 - fixtures
    APP_KEY,
    WIDGET,
    LegacyPolicy,
    Only,
    Policy,
    api,
    app_settings,
    forget,
    frozen,
    identifiers,
    people,
    policy,
    post_visit,
    read,
    register,
    visit,
    widget,
)
from tests.testapp.models import Widget

NOW = "2026-12-24"
NOT_FOUND = {"detail": "Not found."}
MONTHS_2026 = [f"2026-{month:02d}-01" for month in range(1, 13)]
pytestmark = pytest.mark.django_db


@pytest.fixture
def reader_user(policy):
    return people(1, start=100)[0]


@pytest.fixture
def reader(reader_user):
    return api(reader_user)


def numbers(reader, scope, *, days=7, on=NOW):
    return read(reader, "numbers", scope, on=on, days=days).json()


def per_day(body, block="current"):
    return {row["day"]: row["people"] for row in body[block]["per_day"]}


# -- F06: numbers for a scope ------------------------------------------------


@pytest.mark.parametrize(("days", "start"), [(7, "2026-12-18"), (30, "2026-11-25")])
def test_an_app_that_never_counted_shows_everything_as_missing(policy, widget, reader, days, start):
    body = numbers(reader, widget, days=days)
    assert (body["days"], body["today"], body["timezone"], body["first_day"]) == (days, NOW, "Europe/Zurich", None)
    current = body["current"]
    assert (current["from"], current["to"], current["people"]) == (start, NOW, None)
    assert len(current["per_day"]) == days
    assert (current["per_day"][0]["day"], current["per_day"][-1]["day"]) == (start, NOW)
    assert all(row["people"] is None for row in current["per_day"])
    assert body["previous"] is None
    assert [(m["month"], m["people"], m["partial"]) for m in body["months"]] == [
        (month, None, month == "2026-12-01") for month in MONTHS_2026
    ]
    assert body["month_average"] is None


def test_from_the_first_day_a_day_without_anybody_is_zero_and_before_it_is_missing(policy, widget, reader):
    users = people(9)
    plan = {"2026-12-20": users[0:4], "2026-12-22": users[4:9], "2026-12-23": [users[0], users[1], users[4]],
            "2026-12-24": [users[0], users[8]]}
    for day, who in plan.items():
        for user in who:
            visit(user, widget, "program", on=day)
    body = numbers(reader, widget)
    assert body["first_day"] == "2026-12-20"
    assert per_day(body) == {
        "2026-12-18": None, "2026-12-19": None, "2026-12-20": 4, "2026-12-21": 0,
        "2026-12-22": 5, "2026-12-23": 3, "2026-12-24": 2,
    }
    assert body["current"]["people"] == 9
    assert body["previous"] is None
    assert [m["people"] for m in body["months"]] == [None] * 11 + [9]
    assert body["months"][-1]["partial"] is True
    assert body["month_average"] == 9.0


def test_the_counting_is_the_one_of_the_app_so_a_scope_nobody_opened_shows_zero(policy, widget, reader):
    idle = Widget.objects.create(name="Idle")
    visit(people(1)[0], widget, "program", on="2026-12-20")
    body = numbers(reader, idle)
    assert body["first_day"] == "2026-12-20"
    assert per_day(body)["2026-12-19"] is None
    assert [per_day(body)[f"2026-12-{day}"] for day in range(20, 25)] == [0] * 5
    assert body["current"]["people"] == 0
    assert [m["people"] for m in body["months"]] == [None] * 11 + [0]
    assert body["month_average"] == 0.0
    areas = read(reader, "areas", idle, on=NOW, days=7).json()["areas"]
    assert [(a["people"], a["year_average_per_month"]) for a in areas] == [(0, 0.0)] * 3


@pytest.mark.parametrize(
    ("days", "first_visit", "complete"),
    [(7, "2026-12-11", True), (7, "2026-12-12", False), (30, "2026-10-26", True), (30, "2026-10-27", False)],
)
def test_the_time_before_is_shown_only_if_it_was_counted_completely(policy, widget, reader, days, first_visit, complete):
    visit(people(1)[0], widget, "program", on=first_visit)
    body = numbers(reader, widget, days=days)
    if not complete:
        assert body["previous"] is None
        return
    previous = body["previous"]
    assert previous["from"] == first_visit
    assert previous["to"] == ("2026-12-17" if days == 7 else "2026-11-24")
    assert len(previous["per_day"]) == days
    assert previous["per_day"][0]["people"] == 1 and previous["people"] == 1
    assert all(row["people"] == 0 for row in previous["per_day"][1:])


def test_people_over_many_days_are_not_made_up_where_only_sums_are_left(policy, widget, reader):
    first, second = people(2)
    policy.retention = 1
    visit(first, widget, "program", on="2026-11-29")
    visit(first, widget, "program", on="2026-12-02")
    visit(second, widget, "participants", on="2026-12-02")
    forget("2026-12-05")
    body = numbers(reader, widget, on="2026-12-05")
    assert per_day(body) == {
        "2026-11-29": 1, "2026-11-30": 0, "2026-12-01": 0, "2026-12-02": 2,
        "2026-12-03": 0, "2026-12-04": 0, "2026-12-05": 0,
    }
    assert body["current"]["people"] is None
    assert {m["month"]: m["people"] for m in body["months"]}["2026-11-01"] == 1
    assert body["months"][-1]["people"] == 2 and body["month_average"] == 1.5
    areas = read(reader, "areas", widget, on="2026-12-05", days=7).json()["areas"]
    assert all(row["people"] is None for row in areas)


def test_people_over_many_days_are_counted_when_counting_began_inside_the_month_with_a_short_retention(
    policy, widget, reader
):
    policy.retention = 1
    visit(people(1)[0], widget, "program", on="2026-12-01")
    # The span reaches back into November, but every counted day still has its rows.
    body = numbers(reader, widget, on="2026-12-03")
    assert body["first_day"] == "2026-12-01"
    assert body["current"]["people"] == 1
    areas = read(reader, "areas", widget, on="2026-12-03", days=7).json()["areas"]
    assert {row["area"]: row["people"] for row in areas} == {"program": 1, "participants": 0, "documents": 0}


def test_people_over_many_days_are_not_counted_from_partial_rows_after_the_app_raised_the_retention(
    policy, widget, reader
):
    first, second = people(2)
    policy.retention = 1
    visit(first, widget, "program", on="2026-11-29")
    visit(second, widget, "program", on="2026-12-02")
    forget("2026-12-05")
    assert not ActivityVisit.objects.filter(day="2026-11-29").exists()
    policy.retention = None  # the policy now holds rows for longer, but the rows of 2026-11-29 are gone
    body = numbers(reader, widget, on="2026-12-05")
    assert per_day(body)["2026-11-29"] == 1
    assert body["current"]["people"] is None
    areas = read(reader, "areas", widget, on="2026-12-05", days=7).json()["areas"]
    assert all(row["people"] is None for row in areas)


def test_numbers_stay_the_same_when_the_rows_with_a_person_are_forgotten(policy, widget, reader):
    a, b, c = people(3)
    for user, area, day in [
        (a, "program", "2026-02-10"), (b, "participants", "2026-02-10"), (c, "program", "2026-02-20"),
        (a, "program", "2026-06-05"), (a, "program", "2026-11-03"), (b, "participants", "2026-11-03"),
        (a, "program", "2026-12-20"),
    ]:
        visit(user, widget, area, on=day)

    def ask():
        return [read(reader, name, widget, on=NOW, days=d).json() for name in ("numbers", "areas") for d in (7, 30)]

    before = ask()
    assert ActivityVisit.objects.filter(day__lt="2026-09-24").count() == 4
    forget(NOW)
    assert not ActivityVisit.objects.filter(day__lt="2026-09-24").exists()
    assert ask() == before

    _, thirty, _, areas = before
    assert thirty["first_day"] == "2026-02-10"
    assert [m["people"] for m in thirty["months"]] == [None, 3, 0, 0, 0, 1, 0, 0, 0, 0, 2, 1]
    assert thirty["month_average"] == pytest.approx(7 / 11, abs=0.01)
    assert thirty["previous"]["people"] == 2 and per_day(thirty, "previous")["2026-11-03"] == 2
    assert thirty["current"]["people"] == 1
    assert [(r["area"], r["people"]) for r in areas["areas"]] == [("program", 1), ("participants", 0), ("documents", 0)]
    assert [r["year_average_per_month"] for r in areas["areas"]] == [
        pytest.approx(5 / 11, abs=0.01), pytest.approx(2 / 11, abs=0.01), 0.0,
    ]


@pytest.mark.parametrize(
    ("early", "late", "next_day", "read_on", "two_visits_on", "one_visit_on"),
    [
        ("2026-03-28T23:00:00Z", "2026-03-29T21:59:59Z", "2026-03-29T22:00:00Z", "2026-04-01", "2026-03-29", "2026-03-30"),
        ("2026-10-24T22:00:00Z", "2026-10-25T22:59:59Z", "2026-10-25T23:00:00Z", "2026-10-28", "2026-10-25", "2026-10-26"),
    ],
    ids=["clock-forward", "clock-back"],
)
def test_the_change_of_the_clock_keeps_every_day_whole(policy, widget, reader, early, late, next_day, read_on, two_visits_on, one_visit_on):
    users = people(3)
    visit(users[0], widget, "program", on=early)
    visit(users[1], widget, "program", on=late)
    visit(users[2], widget, "program", on=next_day)
    body = numbers(reader, widget, on=read_on)
    days = per_day(body)
    assert len(days) == 7 and days[two_visits_on] == 2 and days[one_visit_on] == 1


def test_today_changes_at_midnight_of_the_app_not_of_utc(policy, widget, reader):
    assert numbers(reader, widget, on="2026-06-14T21:59:59Z")["today"] == "2026-06-14"
    after = numbers(reader, widget, on="2026-06-14T22:00:00Z")
    assert (after["today"], after["current"]["to"]) == ("2026-06-15", "2026-06-15")


def test_a_month_ends_at_midnight_of_the_app(policy, widget, reader):
    first, second = people(2)
    visit(first, widget, "program", on="2026-06-30T21:59:59Z")
    visit(second, widget, "program", on="2026-06-30T22:00:00Z")
    body = numbers(reader, widget, on="2026-07-02")
    months = {m["month"]: m["people"] for m in body["months"]}
    assert (months["2026-06-01"], months["2026-07-01"]) == (1, 1)
    assert len(months) == 12 and min(months) == "2025-08-01"
    assert per_day(body)["2026-06-30"] == 1 and per_day(body)["2026-07-01"] == 1


@pytest.mark.parametrize("days", [None, "", "8", "abc", "0"])
def test_only_seven_or_thirty_days_can_be_asked_for(policy, widget, reader, days):
    params = {} if days is None else {"days": days}
    assert read(reader, "numbers", widget, on=NOW, **params).status_code == 400


# -- F07: areas --------------------------------------------------------------


def _busy_week(policy, widget):
    a, b, c = people(3)
    other = Widget.objects.create(name="Scope B")
    policy.extra_scopes = [(WIDGET, str(other.pk))]
    for user, days, areas in [(a, ("22", "23", "24"), ("program", "participants")),
                              (b, ("23",), ("program", "participants")), (c, ("24",), ("program",))]:
        for day in days:
            for area in areas:
                visit(user, widget, area, on=f"2026-12-{day}")
    return other


def test_a_person_in_several_areas_and_days_counts_once_per_day_scope_and_area(policy, widget, reader):
    other = _busy_week(policy, widget)
    for scope in (widget, other):
        body = numbers(reader, scope)
        assert [per_day(body)[f"2026-12-{day}"] for day in (22, 23, 24)] == [1, 2, 2]
        assert body["current"]["people"] == 3 and body["months"][-1]["people"] == 3
        areas = read(reader, "areas", scope, on=NOW, days=7).json()
        assert [(r["area"], r["people"], r["year_average_per_month"]) for r in areas["areas"]] == [
            ("program", 3, 3.0), ("participants", 2, 2.0), ("documents", 0, 0.0),
        ]
        assert [r["name"] for r in areas["areas"]] == ["Programme", "Participants", "Documents"]
        assert (areas["from"], areas["to"], areas["first_day"]) == ("2026-12-18", NOW, "2026-12-22")


def test_a_reader_of_a_policy_without_areas_sees_no_areas(policy, register, widget, reader):
    register(Only(policy, "can_read_visits"))
    body = read(reader, "areas", widget, on=NOW, days=7).json()
    assert body["areas"] == []


def test_the_areas_of_an_app_that_never_counted_are_listed_and_missing(policy, widget, reader):
    areas = read(reader, "areas", widget, on=NOW, days=30).json()
    assert areas["first_day"] is None
    assert [(r["area"], r["people"], r["year_average_per_month"]) for r in areas["areas"]] == [
        (key, None, None) for key in ("documents", "participants", "program")
    ]


# -- F08: comparison ---------------------------------------------------------


def _compare(reader, **kw):
    return read(reader, "compare", on=NOW, **kw)


def test_comparison_counts_openers_and_expected_people_who_never_opened(policy, widget, reader):
    w1, w2, w3, w4 = [Widget.objects.create(name=f"W{i}") for i in range(4)]
    users = people(6)
    for scope, who in [(w1, (0, 1, 5)), (w3, (2,)), (w4, (0,))]:
        for index in who:
            visit(users[index], scope, "program", on="2026-12-20")
    policy.readable = [str(w2.pk), str(w1.pk), str(w3.pk), "424242"]
    policy.expected = {
        str(w1.pk): [users[0].pk, users[1].pk, users[2].pk], str(w2.pk): [users[0].pk, users[1].pk],
        "424242": [users[3].pk],
    }
    objects = _compare(reader).json()["objects"]
    assert objects == [
        {"object_id": str(w2.pk), "opened_people": 0, "never_opened_people": 2, "final": False},
        {"object_id": str(w1.pk), "opened_people": 3, "never_opened_people": 1, "final": False},
        {"object_id": str(w3.pk), "opened_people": 1, "never_opened_people": 0, "final": False},
        {"object_id": "424242", "opened_people": 0, "never_opened_people": 1, "final": False},
    ]


def test_comparison_shows_fixed_numbers_for_an_object_that_has_ended(policy, widget, reader):
    assert take_over_final_numbers(app_key=APP_KEY, content_type_label=WIDGET, object_id=widget.pk, opened_people=25, never_opened_people=0)
    policy.readable = [str(widget.pk)]
    policy.expected = {str(widget.pk): [people(1)[0].pk]}
    assert _compare(reader).json()["objects"] == [
        {"object_id": str(widget.pk), "opened_people": 25, "never_opened_people": 0, "final": True}
    ]


def test_comparison_is_the_right_to_see_the_list_not_to_read_each_scope(policy, register, widget, reader):
    policy.readable = [str(widget.pk)]
    register(Only(policy, "readable_visit_objects", "expected_people"))
    assert [o["object_id"] for o in _compare(reader).json()["objects"]] == [str(widget.pk)]
    assert read(reader, "numbers", widget, on=NOW, days=7).status_code == 404


def test_comparison_without_who_is_expected_says_null_and_an_empty_list_is_empty(policy, register, widget, reader):
    policy.readable = [str(widget.pk)]
    register(Only(policy, "readable_visit_objects"))
    (row,) = _compare(reader).json()["objects"]
    assert (row["opened_people"], row["never_opened_people"]) == (0, None)
    policy.readable = []
    assert _compare(reader).json() == {"objects": []}


def test_the_number_of_queries_does_not_grow_with_the_number_of_objects(policy, reader):
    people_here = people(3)

    def make(count, offset):
        ids = []
        for i in range(count):
            scope = Widget.objects.create(name=f"W{offset + i}")
            ids.append(str(scope.pk))
            if i % 3 == 0:
                take_over_final_numbers(app_key=APP_KEY, content_type_label=WIDGET, object_id=scope.pk, opened_people=4, never_opened_people=1)
            else:
                take_over_openings(app_key=APP_KEY, content_type_label=WIDGET, object_id=scope.pk,
                                   openings=[(u.pk, datetime.date(2026, 11, 1)) for u in people_here[: i % 3 + 1]])
            policy.expected[str(scope.pk)] = [u.pk for u in people_here]
        return ids

    policy.readable = make(3, 0)
    _compare(reader)  # warm the content type cache
    policy.calls.clear()
    with CaptureQueriesContext(connection) as small:
        assert len(_compare(reader).json()["objects"]) == 3
    assert policy.calls["expected_people"] == 1 and policy.calls["readable_visit_objects"] == 1
    policy.readable += make(27, 3)
    policy.calls.clear()
    with CaptureQueriesContext(connection) as large:
        assert len(_compare(reader).json()["objects"]) == 30
    assert policy.calls["expected_people"] == 1 and policy.calls["readable_visit_objects"] == 1
    assert len(large) == len(small) > 0


# -- F09: one object ---------------------------------------------------------


def test_one_object_shows_openers_missing_expected_people_and_areas(policy, widget, reader):
    users = people(5)
    policy.expected = {str(widget.pk): [u.pk for u in users]}
    for user, area, day in [(users[0], "program", "2026-11-03"), (users[0], "participants", "2026-12-10"),
                            (users[1], "program", "2026-12-01"), (users[2], "documents", "2026-12-12")]:
        visit(user, widget, area, on=day)
    body = read(reader, "object", widget, on=NOW).json()
    assert body == {
        "final": False, "opened_people": 3, "never_opened_people": 2, "first_opened_on": "2026-11-03",
        "areas": [
            {"area": "program", "name": "Programme", "people": 2},
            {"area": "documents", "name": "Documents", "people": 1},
            {"area": "participants", "name": "Participants", "people": 1},
        ],
        "areas_known_since": "2026-11-03",
    }


def test_one_object_nobody_opened(policy, widget, reader):
    body = read(reader, "object", widget, on=NOW).json()
    assert body == {
        "final": False, "opened_people": 0, "never_opened_people": 0, "first_opened_on": None,
        "areas": [{"area": key, "name": name, "people": 0} for key, name in sorted(policy.areas.items())],
        "areas_known_since": None,
    }
    policy.expected = {str(widget.pk): [people(1)[0].pk]}
    assert read(reader, "object", widget, on=NOW).json()["never_opened_people"] == 1


def test_who_opened_an_object_outlives_the_rows_its_areas_are_counted_from(policy, widget, reader):
    old, recent = people(2)
    visit(old, widget, "program", on="2026-08-01")
    visit(recent, widget, "participants", on="2026-12-01")
    forget(NOW)
    body = read(reader, "object", widget, on=NOW).json()
    assert (body["opened_people"], body["first_opened_on"], body["areas_known_since"]) == (2, "2026-08-01", "2026-12-01")
    assert {a["area"]: a["people"] for a in body["areas"]} == {"program": 0, "participants": 1, "documents": 0}


def test_a_fixed_object_shows_its_fixed_numbers_while_visits_are_still_counted(policy, widget, reader):
    take_over_final_numbers(app_key=APP_KEY, content_type_label=WIDGET, object_id=widget.pk, opened_people=25, never_opened_people=None)
    visit(people(1)[0], widget, "program", on="2026-12-20")
    assert not ActivityOpening.objects.exists()  # a fixed object takes no new row that says who
    body = read(reader, "object", widget, on=NOW).json()
    assert (body["final"], body["opened_people"], body["never_opened_people"], body["first_opened_on"]) == (True, 25, None, None)
    assert {a["area"]: a["people"] for a in body["areas"]}["program"] == 1


# -- F10: never who ----------------------------------------------------------

ALLOWED_KEYS = {
    "days", "timezone", "today", "first_day", "current", "previous", "months", "month_average", "from", "to",
    "people", "per_day", "day", "month", "partial", "area", "name", "year_average_per_month", "areas", "objects",
    "object_id", "opened_people", "never_opened_people", "final", "first_opened_on", "areas_known_since", "detail",
}


def _only_numbers(node):
    if isinstance(node, dict):
        assert set(node) <= ALLOWED_KEYS, set(node) - ALLOWED_KEYS
        for value in node.values():
            _only_numbers(value)
    elif isinstance(node, list):
        assert all(isinstance(item, dict) for item in node), "a list of single values could hold ids"
        for item in node:
            _only_numbers(item)


@pytest.fixture
def busy(policy, widget, reader):
    users = people(6)
    other = Widget.objects.create(name="Scope B")
    policy.extra_scopes = [(WIDGET, str(other.pk))]
    policy.expected = {str(widget.pk): [u.pk for u in users] + [999999], str(other.pk): [users[0].pk]}
    policy.readable = [str(widget.pk), str(other.pk), "4242"]
    for index, user in enumerate(users):
        for day in ("2026-02-10", "2026-11-03", "2026-12-20", "2026-12-24"):
            visit(user, widget, ("program", "participants")[index % 2], on=day)
    forget(NOW)
    take_over_final_numbers(app_key=APP_KEY, content_type_label=WIDGET, object_id="4242", opened_people=5, never_opened_people=1)
    return users


def _everything(reader, widget):
    answers = [read(reader, name, widget, on=NOW, days=d) for name in ("numbers", "areas") for d in (7, 30)]
    answers += [read(reader, "object", widget, on=NOW), read(reader, "object", "4242", on=NOW), read(reader, "compare", on=NOW)]
    answers += [read(reader, "numbers", widget, on=NOW, days=99), read(reader, "numbers", widget, on=NOW)]
    answers += [read(reader, "object", widget, on=NOW, app_key="unknown-app")]
    answers += [post_visit(reader, widget, "not-an-area", on=NOW), post_visit(reader, widget, "program", on=NOW)]
    return answers


def test_no_answer_or_error_contains_a_person_an_id_or_a_list_of_them(busy, widget, reader, reader_user):
    answers = _everything(reader, widget)
    assert {a.status_code for a in answers} == {200, 400, 404, 204}
    for answer in answers:
        text = answer.content.decode()
        assert not [token for token in identifiers([*busy, reader_user]) if token in text]
        if text:
            _only_numbers(answer.json())


def test_no_log_line_names_a_person(busy, policy, widget, reader, reader_user, caplog):
    caplog.set_level(logging.DEBUG)
    user = busy[0]
    secret = f"duplicate key user_id={user.pk} {user.email} {user.username}"
    with mock.patch.object(ActivityVisit.objects, "bulk_create", side_effect=DatabaseError(secret)):
        assert post_visit(api(user), widget, "documents", on=NOW).status_code == 204
    _everything(reader, widget)
    policy.failure = RuntimeError(f"boom {secret}")
    with pytest.raises(CommandError) as raised:
        forget(NOW)
    assert any("not stored" in record.getMessage() for record in caplog.records)
    assert any("forgetting failed" in record.getMessage().lower() for record in caplog.records)
    for token in identifiers([*busy, reader_user]):
        assert token not in caplog.text
        assert token not in str(raised.value)


def test_the_former_query_keeps_its_form(register, widget):
    class Both(LegacyPolicy, Policy):
        pass

    register(Both())
    client = api(people(1)[0])
    ping = {"app_key": APP_KEY, "content_type": WIDGET, "object_id": str(widget.pk)}
    with frozen(NOW):
        assert client.post("/activity/ping/", ping, format="json").status_code == 204
        body = client.get("/activity/query/", {**ping, "range": "1d"}).json()
    assert set(body) == {"granularity", "buckets"} and body["granularity"] == "hour"
    (bucket,) = body["buckets"]
    assert set(bucket) == {"bucket_start", "distinct_users", "presence_hours"} and bucket["distinct_users"] == 1


# -- F15: who reads ----------------------------------------------------------


def _ask(client, endpoint, scope, *, app_key=APP_KEY, content_type=WIDGET):
    extra = {"days": 7} if endpoint in ("numbers", "areas") else {}
    return read(client, endpoint, None if endpoint == "compare" else scope, on=NOW, app_key=app_key,
                content_type=content_type, **extra)


@pytest.mark.parametrize("endpoint", ["numbers", "areas", "object", "compare"])
def test_a_refusal_of_any_kind_looks_like_something_that_does_not_exist(policy, register, widget, reader, endpoint):
    assert _ask(reader, endpoint, widget).status_code == 200
    refusals = []
    register(LegacyPolicy())
    refusals.append(_ask(reader, endpoint, widget))
    register(Only(policy, "visit_areas", "can_record_visit"))
    refusals.append(_ask(reader, endpoint, widget))
    own_right = "readable_visit_objects" if endpoint != "compare" else "can_read_visits"
    register(Only(policy, own_right, "visit_areas"))
    refusals.append(_ask(reader, endpoint, widget))
    register(policy)
    refusals.append(_ask(reader, endpoint, widget, app_key="unknown-app"))
    refusals.append(_ask(reader, endpoint, widget, content_type="nowhere.nothing"))
    if endpoint != "compare":
        policy.readers = set()
        refusals.append(_ask(reader, endpoint, widget))
    assert [(r.status_code, r.json()) for r in refusals] == [(404, NOT_FOUND)] * len(refusals)


@pytest.mark.parametrize("endpoint", ["numbers", "areas", "object"])
def test_the_right_is_per_scope_and_per_person(policy, widget, endpoint):
    other = Widget.objects.create(name="Scope B")
    allowed, refused = people(2)
    policy.readers = {allowed.pk}
    policy.readable_scopes = {str(widget.pk)}
    assert _ask(api(allowed), endpoint, widget).status_code == 200
    assert _ask(api(allowed), endpoint, other).status_code == 404
    assert _ask(api(refused), endpoint, widget).status_code == 404


@pytest.mark.parametrize("endpoint", ["numbers", "areas", "object", "compare"])
def test_a_person_who_is_not_signed_in_reads_nothing(policy, widget, endpoint):
    assert _ask(api(), endpoint, widget).status_code in (401, 403)


@pytest.mark.parametrize("endpoint", ["numbers", "areas", "object", "compare"])
def test_a_missing_parameter_is_a_400(policy, reader, endpoint):
    assert reader.get(f"/activity/visits/{endpoint}/", {}).status_code == 400
