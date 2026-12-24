"""Forgetting who, the nightly command, deleted accounts, taking over (DCM-ACT-2, F11 to F14)."""

import datetime
from unittest import mock

import pytest
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import CommandError
from django.db.models.query import QuerySet

from django_core_micha.activity.models import (
    ActivityObjectFinal,
    ActivityOpening,
    ActivityVisit,
    ActivityVisitSum,
)
from django_core_micha.activity.services import ActivityValidationError
from django_core_micha.activity.takeover import take_over_final_numbers, take_over_openings
from django_core_micha.activity.tests.visit_support import (  # noqa: F401 - fixtures
    APP_KEY,
    WIDGET,
    Only,
    Policy,
    api,
    app_settings,
    forget,
    people,
    policy,
    read,
    register,
    snapshot,
    visit,
    widget,
)
from tests.testapp.models import Widget

NOW = "2026-12-24"
START, TODAY, CUTOFF = datetime.date(2026, 9, 1), datetime.date(2026, 12, 24), datetime.date(2026, 9, 24)
AREA_KEYS = ["program", "participants", "documents"]
pytestmark = pytest.mark.django_db


@pytest.fixture
def reader(policy):
    return api(people(1, start=100)[0])


def sums_of(scope):
    rows = ActivityVisitSum.objects.filter(object_id=str(scope.pk))
    return {(kind, str(period), area): n for kind, period, area, n in rows.values_list("kind", "period", "area", "people")}


def view(reader, scope):
    return [read(reader, name, scope, on=NOW, days=30).json() for name in ("numbers", "areas")]


# -- a long run of days, the same state however the nights went ---------------


def visits_on(day):
    """Who visits which area on a day: at least two of the three people, never the same pattern twice in a row."""
    n = day.toordinal()
    return [(i, AREA_KEYS[(n + i) % 3]) for i in range(3) if (n + i) % 4]


def all_days():
    return [START + datetime.timedelta(days=i) for i in range((TODAY - START).days + 1)]


def build(widget, users, *, each_night=None):
    for day in all_days():
        for index, area in visits_on(day):
            visit(users[index], widget, area, on=day.isoformat())
        if each_night is not None:
            each_night(day)


def expected_state(users):
    rows = {(users[i].pk, day, area) for day in all_days() if day >= CUTOFF for i, area in visits_on(day)}
    sums = {}
    for day in all_days():
        if day < TODAY:
            todays = visits_on(day)
            sums[("day", str(day), "")] = len(todays)
            for area in AREA_KEYS:
                if any(a == area for _, a in todays):
                    sums[("day", str(day), area)] = sum(1 for _, a in todays if a == area)
    for month in (9, 10, 11):
        in_month = [(i, a) for day in all_days() if day.month == month for i, a in visits_on(day)]
        sums[("month", f"2026-{month:02d}-01", "")] = len({i for i, _ in in_month})
        for area in AREA_KEYS:
            who = {i for i, a in in_month if a == area}
            if who:
                sums[("month", f"2026-{month:02d}-01", area)] = len(who)
    return rows, sums


def assert_final_state(widget, users):
    rows, sums = expected_state(users)
    assert set(ActivityVisit.objects.values_list("user_id", "day", "area")) == rows
    assert ActivityVisit.objects.count() == len(rows)
    assert sums_of(widget) == sums
    assert ActivityVisitSum.objects.count() == len(sums)


@pytest.mark.parametrize("schedule", ["nightly", "weekly", "first-of-month", "only-at-the-end"])
def test_missed_nights_are_made_up_and_the_state_is_the_same_whatever_the_nights(policy, widget, schedule):
    users = people(3)
    runs = {
        "nightly": lambda d: True,
        "weekly": lambda d: (d - START).days % 7 == 6,
        "first-of-month": lambda d: d.day == 1,
        "only-at-the-end": lambda d: False,
    }[schedule]
    build(widget, users, each_night=lambda day: forget(day.isoformat()) if runs(day) and day != TODAY else None)
    forget(NOW)
    assert_final_state(widget, users)
    settled = snapshot()
    forget(NOW)
    assert snapshot() == settled


@pytest.mark.parametrize("error", [RuntimeError("interrupted"), KeyboardInterrupt()], ids=["fails", "killed"])
@pytest.mark.parametrize("which_deletion", [1, 3, 23])
def test_an_interruption_between_a_sum_and_the_deletion_loses_and_doubles_nothing(policy, widget, reader, error, which_deletion):
    users = people(3)
    build(widget, users)
    before = view(reader, widget)
    original, seen = QuerySet.delete, []

    def delete(self):
        if self.model is ActivityVisit:
            seen.append(1)
            if len(seen) == which_deletion:
                raise error
        return original(self)

    outcome = KeyboardInterrupt if isinstance(error, KeyboardInterrupt) else CommandError
    with mock.patch.object(QuerySet, "delete", delete), pytest.raises(outcome):
        forget(NOW)
    assert len(seen) == which_deletion
    held = set(ActivityVisit.objects.values_list("day", flat=True))
    stored = {datetime.date.fromisoformat(p) for k, p, a in sums_of(widget) if k == "day" and a == ""}
    assert not [day for day in all_days() if day < TODAY and day not in held and day not in stored]
    assert sum(1 for day in all_days() if day < CUTOFF and day not in held) == which_deletion - 1
    assert view(reader, widget) == before

    forget(NOW)
    assert_final_state(widget, users)
    assert view(reader, widget) == before


# -- F11: three months, and what is kept --------------------------------------


def test_rows_with_a_person_go_after_three_months_and_their_sums_are_stored_first(policy, widget):
    a, b, c = people(3)
    for user, area, day in [(a, "program", "2026-09-05"), (a, "program", "2026-09-23"), (b, "participants", "2026-09-23"),
                            (a, "program", "2026-09-24"), (c, "program", "2026-09-28")]:
        visit(user, widget, area, on=day)
    forget(NOW)
    assert sorted(str(d) for d in ActivityVisit.objects.values_list("day", flat=True)) == ["2026-09-24", "2026-09-28"]
    assert sums_of(widget) == {
        ("day", "2026-09-05", ""): 1, ("day", "2026-09-05", "program"): 1,
        ("day", "2026-09-23", ""): 2, ("day", "2026-09-23", "program"): 1, ("day", "2026-09-23", "participants"): 1,
        ("day", "2026-09-24", ""): 1, ("day", "2026-09-24", "program"): 1,
        ("day", "2026-09-28", ""): 1, ("day", "2026-09-28", "program"): 1,
        ("month", "2026-09-01", ""): 3, ("month", "2026-09-01", "program"): 2, ("month", "2026-09-01", "participants"): 1,
    }
    forget("2026-12-25")
    assert [str(d) for d in ActivityVisit.objects.values_list("day", flat=True)] == ["2026-09-28"]
    assert ("day", "2026-09-24", "") in sums_of(widget)


def test_sums_and_fixed_numbers_hold_no_person():
    # The exact fields: a person kept as text or as a number would not be a relation.
    assert {f.name for f in ActivityVisitSum._meta.get_fields()} == {
        "id", "app_key", "content_type", "object_id", "area", "kind", "period", "people",
    }
    assert {f.name for f in ActivityObjectFinal._meta.get_fields()} == {
        "id", "app_key", "content_type", "object_id", "opened_people", "never_opened_people", "fixed_on",
    }


def test_an_ended_id_nobody_opened_is_not_fixed(policy, widget):
    visit(people(1)[0], widget, "program", on="2026-12-20")
    policy.ended_objects = lambda **kwargs: ["999999"]
    forget(NOW)
    assert not ActivityObjectFinal.objects.exists()


def test_an_app_can_keep_rows_for_less_than_three_months_but_not_for_more(policy, widget):
    a, b = people(2)
    policy.retention = 30
    visit(a, widget, "program", on="2026-11-20")
    visit(b, widget, "program", on="2026-11-25")
    forget(NOW)
    assert [str(d) for d in ActivityVisit.objects.values_list("day", flat=True)] == ["2026-11-25"]
    assert sums_of(widget)[("day", "2026-11-20", "")] == 1

    policy.retention = 365
    visit(a, widget, "program", on="2026-09-23")
    visit(b, widget, "program", on="2026-09-24")
    forget(NOW)
    assert sorted(str(d) for d in ActivityVisit.objects.values_list("day", flat=True)) == ["2026-09-24", "2026-11-25"]


def test_a_short_retention_keeps_the_rows_of_the_running_month_until_it_is_over(policy, widget):
    """The sum of a month needs all its rows, so the running month is never cut."""
    a, b = people(2)
    policy.retention = 7
    visit(a, widget, "program", on="2026-11-28")
    visit(b, widget, "program", on="2026-12-10")
    forget(NOW)
    assert [str(d) for d in ActivityVisit.objects.values_list("day", flat=True)] == ["2026-12-10"]
    assert sums_of(widget)[("month", "2026-11-01", "")] == 1

    forget("2027-01-02")
    assert not ActivityVisit.objects.exists()
    assert sums_of(widget)[("month", "2026-12-01", "")] == 1
    assert sums_of(widget)[("day", "2026-12-10", "")] == 1


def _ended_setup(policy, widget):
    users = people(4)
    policy.expected = {str(widget.pk): [u.pk for u in users[:3]]}
    policy.readable = [str(widget.pk)]
    visit(users[0], widget, "program", on="2026-12-20")
    visit(users[1], widget, "program", on="2026-12-20")
    return users


def _compare(reader, on):
    return read(reader, "compare", on=on).json()["objects"]


def test_who_opened_an_object_is_kept_until_the_app_says_it_has_ended(policy, widget, reader):
    users = _ended_setup(policy, widget)
    other = Widget.objects.create(name="Other")
    visit(users[3], other, "program", on="2026-12-20")
    forget(NOW)
    assert ActivityOpening.objects.count() == 3 and not ActivityObjectFinal.objects.exists()
    assert policy.ended_asked == [sorted([str(widget.pk), str(other.pk)])]
    assert _compare(reader, NOW) == [{"object_id": str(widget.pk), "opened_people": 2, "never_opened_people": 1, "final": False}]

    # The end moves forward: the person who opened it meanwhile is part of the fixed numbers.
    visit(users[2], widget, "participants", on="2026-12-25")
    policy.expected[str(widget.pk)] = [u.pk for u in users]
    policy.ended = {str(widget.pk)}
    forget("2026-12-26")
    final = ActivityObjectFinal.objects.get(object_id=str(widget.pk))
    assert (final.opened_people, final.never_opened_people, str(final.fixed_on)) == (3, 1, "2026-12-26")
    assert not ActivityOpening.objects.filter(object_id=str(widget.pk)).exists()
    assert ActivityOpening.objects.filter(object_id=str(other.pk)).count() == 1

    # The end moves back and the people expected change: the fixed numbers stay, the counting over time goes on.
    policy.ended = set()
    policy.expected[str(widget.pk)] = [u.pk for u in users[:2]]
    assert visit(users[3], widget, "program", on="2026-12-27")
    forget("2026-12-27")
    assert not ActivityOpening.objects.filter(object_id=str(widget.pk)).exists()
    assert policy.ended_asked[-1] == [str(other.pk)]
    assert _compare(reader, "2026-12-27") == [{"object_id": str(widget.pk), "opened_people": 3, "never_opened_people": 1, "final": True}]
    body = read(reader, "numbers", widget, on="2026-12-27", days=7).json()
    assert {row["day"]: row["people"] for row in body["current"]["per_day"]}["2026-12-27"] == 1
    assert read(reader, "object", widget, on="2026-12-27").json()["opened_people"] == 3


def test_an_object_fixed_without_a_list_of_expected_people_has_no_second_number(policy, register, widget, reader):
    _ended_setup(policy, widget)
    policy.ended = {str(widget.pk)}
    register(Only(policy, "visit_areas", "can_record_visit", "ended_objects", "readable_visit_objects"))
    forget(NOW)
    final = ActivityObjectFinal.objects.get()
    assert (final.opened_people, final.never_opened_people) == (2, None)
    assert _compare(reader, NOW)[0]["never_opened_people"] is None


@pytest.mark.parametrize("failing", ["ended_objects", "expected_people"])
def test_a_failure_in_the_end_of_objects_does_not_stop_sums_and_forgetting(policy, widget, failing):
    users = people(2)
    visit(users[0], widget, "program", on="2026-08-10")
    visit(users[1], widget, "program", on="2026-12-20")
    policy.expected = {str(widget.pk): [users[0].pk]}
    policy.ended = {str(widget.pk)}
    error = RuntimeError(f"boom {users[0].email} {users[0].pk}")
    policy.failure, policy.expected_failure = (error, None) if failing == "ended_objects" else (None, error)
    with pytest.raises(CommandError) as raised:
        forget(NOW)
    assert APP_KEY in str(raised.value) and users[0].email not in str(raised.value)
    assert [str(d) for d in ActivityVisit.objects.values_list("day", flat=True)] == ["2026-12-20"]
    assert sums_of(widget)[("day", "2026-08-10", "")] == 1 and sums_of(widget)[("month", "2026-08-01", "")] == 1
    assert sums_of(widget)[("day", "2026-12-20", "")] == 1
    assert not ActivityObjectFinal.objects.exists() and ActivityOpening.objects.count() == 2

    policy.failure = policy.expected_failure = None
    forget(NOW)
    assert ActivityObjectFinal.objects.get().opened_people == 2


def test_one_app_that_fails_does_not_stop_the_others(policy, register, widget):
    failing = register(Policy(), "aaa-app")
    failing.failure = RuntimeError("boom")
    user = people(1)[0]
    for key in ("aaa-app", APP_KEY):
        visit(user, widget, "program", on="2026-08-10", app_key=key)
    policy.ended = {str(widget.pk)}
    with pytest.raises(CommandError) as raised:
        forget(NOW)
    assert "aaa-app" in str(raised.value) and APP_KEY not in str(raised.value)
    assert not ActivityVisit.objects.exists()
    assert set(ActivityVisitSum.objects.values_list("app_key", flat=True)) == {"aaa-app", APP_KEY}
    assert list(ActivityObjectFinal.objects.values_list("app_key", flat=True)) == [APP_KEY]


# -- F13: a deleted account ---------------------------------------------------


def test_a_deleted_account_takes_its_rows_along_and_sums_and_fixed_numbers_stay(policy, widget, reader):
    leaving, staying = people(2)
    ended = Widget.objects.create(name="Ended")
    policy.readable = [str(widget.pk), str(ended.pk)]
    for user in (leaving, staying):
        visit(user, widget, "program", on="2026-08-10")
        visit(user, widget, "program", on="2026-12-20")
    forget(NOW)
    take_over_final_numbers(
        app_key=APP_KEY, content_type_label=WIDGET, object_id=ended.pk, opened_people=25, never_opened_people=0
    )
    before = snapshot()
    staying_rows = sorted(ActivityVisit.objects.filter(user=staying).values_list("day", "area"))

    def entry(scope):
        return next(item for item in _compare(reader, NOW) if item["object_id"] == str(scope.pk))

    final_entry = entry(ended)
    assert final_entry == {"object_id": str(ended.pk), "opened_people": 25, "never_opened_people": 0, "final": True}
    assert entry(widget)["opened_people"] == 2

    leaving.delete()
    assert not ActivityVisit.objects.filter(user_id=leaving.pk).exists()
    assert not ActivityOpening.objects.filter(user_id=leaving.pk).exists()
    assert sorted(ActivityVisit.objects.filter(user=staying).values_list("day", "area")) == staying_rows
    after = snapshot()
    assert after["ActivityVisitSum"] == before["ActivityVisitSum"]
    assert after["ActivityObjectFinal"] == before["ActivityObjectFinal"]
    months = {m["month"]: m["people"] for m in read(reader, "numbers", widget, on=NOW, days=7).json()["months"]}
    assert months["2026-08-01"] == 2
    assert entry(widget)["opened_people"] == 1
    assert entry(ended) == final_entry


# -- F14: taking over ---------------------------------------------------------


def _handover(widget, openings):
    return take_over_openings(app_key=APP_KEY, content_type_label=WIDGET, object_id=widget.pk, openings=openings)


def test_who_opened_an_object_before_can_be_taken_over_once_and_again_changes_nothing(policy, widget, reader):
    a, b, c = people(3)
    policy.expected = {str(widget.pk): [a.pk, b.pk, c.pk]}
    day = datetime.date
    handed = [(a.pk, day(2026, 10, 3)), (b.pk, day(2026, 11, 1)), (b.pk, day(2026, 10, 20)), (999999, day(2026, 10, 1))]
    assert _handover(widget, handed) == {"created": 2, "earlier": 0, "skipped": 1}
    taken = snapshot()
    assert _handover(widget, handed) == {"created": 0, "earlier": 0, "skipped": 1}
    assert snapshot() == taken
    assert {o.user_id: str(o.first_day) for o in ActivityOpening.objects.all()} == {a.pk: "2026-10-03", b.pk: "2026-10-20"}

    body = read(reader, "object", widget, on=NOW).json()
    assert (body["opened_people"], body["never_opened_people"], body["first_opened_on"]) == (2, 1, "2026-10-03")
    assert _handover(widget, [(b.pk, day(2026, 10, 1)), (a.pk, day(2026, 11, 30))]) == {"created": 0, "earlier": 1, "skipped": 0}
    assert {o.user_id: str(o.first_day) for o in ActivityOpening.objects.all()} == {a.pk: "2026-10-03", b.pk: "2026-10-01"}


def test_a_first_opened_date_may_be_a_date_or_an_aware_datetime_but_not_a_naive_one(policy, widget):
    (user,) = people(1)
    late_evening_utc = datetime.datetime(2026, 10, 3, 23, 30, tzinfo=datetime.timezone.utc)
    assert _handover(widget, [(user.pk, late_evening_utc)]) == {"created": 1, "earlier": 0, "skipped": 0}
    assert [str(o.first_day) for o in ActivityOpening.objects.all()] == ["2026-10-04"]  # the day in Zurich
    before = snapshot()
    with pytest.raises(ActivityValidationError):
        _handover(widget, [(user.pk, datetime.datetime(2026, 10, 1, 12, 0))])
    assert snapshot() == before


def test_an_opening_left_for_an_object_with_fixed_numbers_is_deleted_without_asking_the_app(policy, register, widget):
    (user,) = people(1)
    take_over_final_numbers(
        app_key=APP_KEY, content_type_label=WIDGET, object_id=widget.pk, opened_people=3, never_opened_people=1
    )
    # What a recording running at the moment of the fixing leaves behind.
    ActivityOpening.objects.create(
        app_key=APP_KEY,
        content_type=ContentType.objects.get_for_model(Widget),
        object_id=str(widget.pk),
        user=user,
        first_day=datetime.date(2026, 12, 20),
    )
    register(Only(policy, "visit_areas", "can_record_visit"))  # no `ended_objects`: the app is not asked
    forget(NOW)
    assert not ActivityOpening.objects.exists()
    assert ActivityObjectFinal.objects.get().opened_people == 3


def test_taking_over_who_opened_does_not_start_the_counting_over_time_earlier(policy, widget, reader):
    (user,) = people(1)
    _handover(widget, [(user.pk, datetime.date(2026, 10, 3))])
    assert not ActivityVisit.objects.exists() and not ActivityVisitSum.objects.exists()
    body = read(reader, "numbers", widget, on=NOW, days=7).json()
    assert body["first_day"] is None and all(row["people"] is None for row in body["current"]["per_day"])

    visit(user, widget, "program", on="2026-12-22")
    body = read(reader, "numbers", widget, on=NOW, days=30).json()
    assert body["first_day"] == "2026-12-22" and body["previous"] is None
    assert [str(o.first_day) for o in ActivityOpening.objects.all()] == ["2026-10-03"]


def test_fixed_numbers_can_be_taken_over_once_and_never_change_afterwards(policy, widget, reader):
    users = people(2)
    policy.readable = [str(widget.pk)]
    _handover(widget, [(u.pk, datetime.date(2026, 10, 3)) for u in users])
    args = {"app_key": APP_KEY, "content_type_label": WIDGET, "object_id": widget.pk}
    assert take_over_final_numbers(**args, opened_people=25, never_opened_people=0) is True
    assert not ActivityOpening.objects.exists()
    taken = snapshot()
    assert take_over_final_numbers(**args, opened_people=3, never_opened_people=9) is False
    assert _handover(widget, [(users[0].pk, datetime.date(2026, 10, 3))]) == {"created": 0, "earlier": 0, "skipped": 1}
    forget(NOW)
    assert snapshot() == taken
    assert _compare(reader, NOW) == [{"object_id": str(widget.pk), "opened_people": 25, "never_opened_people": 0, "final": True}]
    assert not ActivityVisit.objects.exists() and not ActivityVisitSum.objects.exists()
    with pytest.raises(ActivityValidationError):
        take_over_final_numbers(**{**args, "object_id": "8"}, opened_people=-1)


def test_taken_over_openings_make_the_numbers_of_an_object_that_ends_later(policy, widget, reader):
    users = people(3)
    policy.expected = {str(widget.pk): [u.pk for u in users]}
    _handover(widget, [(users[0].pk, datetime.date(2026, 10, 3)), (users[1].pk, datetime.date(2026, 10, 4))])
    policy.ended = {str(widget.pk)}
    forget(NOW)
    final = ActivityObjectFinal.objects.get()
    assert (final.opened_people, final.never_opened_people) == (2, 1)
    assert not ActivityOpening.objects.exists()
