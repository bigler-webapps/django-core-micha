import json
from datetime import datetime, timezone

from django_core_micha.scheduler import engine
from django_core_micha.scheduler.declaration import Command

DAILY = Command("daily_job", None)
FAST = Command("fast_job", 5)


def ts(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc).timestamp()


def recorder(reasons=None):
    calls = []

    def run(command):
        calls.append(command.name)
        return (reasons or {}).get(command.name, "success")

    return calls, run


def test_first_sighting_only_baselines_and_waits_for_next_slot():
    calls, run = recorder()
    state = engine.tick([DAILY], {}, ts(7, 10), run)
    assert calls == [] and state["daily_job"]["ok"] is True
    engine.tick([DAILY], state, ts(7, 23), run)
    assert calls == []
    engine.tick([DAILY], state, ts(8, 4, 1), run)
    assert calls == ["daily_job"]


def test_daily_slot_starts_at_04_utc():
    assert engine.slot_of(DAILY, ts(8, 3, 59)) + 1 == engine.slot_of(DAILY, ts(8, 4))


def test_a_slot_runs_exactly_once():
    calls, run = recorder()
    state = engine.tick([FAST], {}, ts(7, 10, 0), run)
    for minute in (1, 2, 4):
        engine.tick([FAST], state, ts(7, 10, minute), run)
    assert calls == []
    for minute in (5, 6, 9):
        engine.tick([FAST], state, ts(7, 10, minute), run)
    assert calls == ["fast_job"]


def test_missed_slots_are_not_replayed():
    calls, run = recorder()
    state = engine.tick([FAST], {}, ts(7, 10, 0), run)
    engine.tick([FAST], state, ts(7, 12, 0), run)  # two hours of slots missed
    assert calls == ["fast_job"]


def test_failed_command_keeps_failing_until_it_succeeds():
    calls, run = recorder({"daily_job": "command_failed"})
    state = engine.tick([DAILY], {}, ts(7, 10), run)
    engine.tick([DAILY], state, ts(8, 5), run)
    assert state["daily_job"] == {"slot": engine.slot_of(DAILY, ts(8, 5)), "interval": None, "ok": False,
                                  "reason": "command_failed"}
    heartbeat = engine.heartbeat("app", state, ts(8, 5), 123.0)
    assert (heartbeat["status"], heartbeat["reason"], heartbeat["last_success"]) == ("failed", "command_failed", 123.0)
    _, good = recorder()
    engine.tick([DAILY], state, ts(9, 5), good)
    assert engine.heartbeat("app", state, ts(9, 5), 123.0)["status"] == "ok"


def test_one_success_never_clears_another_failure():
    _, run = recorder({"daily_job": "command_timeout"})
    state = engine.tick([DAILY, FAST], {}, ts(7, 10, 0), run)
    engine.tick([DAILY, FAST], state, ts(8, 5, 0), run)
    heartbeat = engine.heartbeat("app", state, ts(8, 5, 1), None)
    assert (heartbeat["status"], heartbeat["reason"]) == ("failed", "command_timeout")


def test_undeclared_commands_leave_the_state():
    _, run = recorder()
    state = engine.tick([DAILY, FAST], {}, ts(7, 10), run)
    engine.tick([DAILY], state, ts(7, 11), run)
    assert set(state) == {"daily_job"}


def test_healthy_heartbeat_contract(tmp_path):
    record = engine.heartbeat("app", {}, 1000.0, None)
    assert record == {"result_version": 1, "status": "ok", "last_attempt": 1000.0, "last_success": 1000.0,
                      "skipped_since": None, "reason": "success"}
    engine.write_heartbeat(tmp_path, "app", record)
    assert json.loads((tmp_path / "scheduled-app.json").read_text()) == record
    assert engine.previous_success(tmp_path, "app") == 1000.0


def test_a_slot_is_recorded_as_started_before_its_command_runs_and_finished_after():
    snapshots = []
    state = engine.tick([DAILY], {}, ts(7, 10), lambda c: "success")
    slot = engine.slot_of(DAILY, ts(8, 5))

    def run(command):
        # what a replacement scheduler would read if this process died right here
        assert snapshots[-1]["daily_job"] == {"slot": slot, "interval": None, "ok": False,
                                              "reason": "unexpected_error"}
        return "success"

    engine.tick([DAILY], state, ts(8, 5), run,
                persist=lambda current: snapshots.append({k: dict(v) for k, v in current.items()}))
    assert [s["daily_job"]["ok"] for s in snapshots] == [False, True]
    assert snapshots[-1]["daily_job"]["slot"] == slot


def test_changing_a_cadence_rebaselines_instead_of_stalling_the_command():
    calls, run = recorder()
    state = engine.tick([Command("job", 5)], {}, ts(7, 10), run)
    engine.tick([Command("job", 5)], state, ts(7, 10, 5), run)
    assert calls == ["job"]
    daily = Command("job", None)
    engine.tick([daily], state, ts(7, 11), run)        # cadence changed: baseline, no run
    assert calls == ["job"] and state["job"]["interval"] is None
    engine.tick([daily], state, ts(8, 4, 1), run)      # next daily slot runs
    assert calls == ["job", "job"]


def test_a_crash_mid_run_leaves_a_started_slot_that_is_never_rerun():
    state = engine.tick([DAILY], {}, ts(7, 10), lambda c: "success")

    def dies(command):
        raise KeyboardInterrupt

    try:
        engine.tick([DAILY], state, ts(8, 5), dies)
    except KeyboardInterrupt:
        pass
    calls, run = recorder()
    engine.tick([DAILY], state, ts(8, 5, 30), run)
    assert calls == []
    assert engine.heartbeat("app", state, ts(8, 6), None)["status"] == "failed"
