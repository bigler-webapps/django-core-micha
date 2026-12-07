import pytest

from django_core_micha.scheduler.declaration import Command, DeclarationError, parse


def test_empty_declares_nothing():
    assert parse(None) == [] and parse("  ") == []


def test_bare_name_is_daily_and_cadence_is_an_interval():
    assert parse("send_digest, poll@5m") == [Command("send_digest", None), Command("poll", 5)]


@pytest.mark.parametrize("spec", [
    "poll@4m", "poll@1m", "poll@0m",       # below five minutes is refused
    "poll@7m", "poll@11m",                 # must divide a day
    "poll@5", "poll@5h", "poll@", "poll@-5m",
    "Poll", "poll;rm", "poll --flag", "poll arg", "9poll",
    "a,,b", "a,a", "a,a@5m",
])
def test_undeclarable_entries_are_refused(spec):
    with pytest.raises(DeclarationError):
        parse(spec)


def test_settings_list_and_tuple_forms_are_accepted():
    assert parse(["a", "b@10m"]) == parse(("a", "b@10m")) == [Command("a", None), Command("b", 10)]


@pytest.mark.parametrize("value", [{"a": 1}, 5, ["a", 1], [None]])
def test_a_setting_that_is_not_a_list_of_strings_is_refused(value):
    with pytest.raises(DeclarationError):
        parse(value)


def test_accepted_intervals_divide_a_day():
    for minutes in (5, 10, 15, 30, 60, 720):
        assert parse(f"c@{minutes}m")[0].interval_minutes == minutes
