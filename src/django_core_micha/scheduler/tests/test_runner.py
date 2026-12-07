import json
import subprocess
import sys
from datetime import datetime, timezone

import pytest
from django.db import connections

from django_core_micha.scheduler import runner
from django_core_micha.scheduler.declaration import Command

NOON = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc).timestamp()


class FakeLock:
    def __init__(self, held):
        self.held = held

    def ensure(self):
        return self.held


def env(tmp_path):
    return {"SCHEDULER_APP_NAME": "demo", "SCHEDULER_STATE_DIR": str(tmp_path)}


def drive(tmp_path, lock, times, calls, commands="job@5m", reason="success"):
    clock = iter(times)

    def run(command, timeout, lock=None):
        calls.append(command.name)
        return reason

    return runner.main(env(tmp_path), declared=commands.split(","), lock=lock, clock=lambda: next(clock),
                       sleep=lambda _s: None, run=run, max_ticks=len(times) // 2)


def heartbeat(tmp_path):
    return json.loads((tmp_path / "scheduled-demo.json").read_text())


def test_holder_runs_each_due_slot_once_and_writes_the_heartbeat(tmp_path):
    calls = []
    # per tick: one clock read for the run, one for the heartbeat
    drive(tmp_path, FakeLock(True), [NOON, NOON, NOON + 300, NOON + 300, NOON + 301, NOON + 301], calls)
    assert calls == ["job"]
    record = heartbeat(tmp_path)
    assert (record["status"], record["reason"], record["result_version"]) == ("ok", "success", 1)


def test_second_instance_does_not_run_or_write(tmp_path):
    calls = []
    drive(tmp_path, FakeLock(False), [NOON, NOON, NOON + 300, NOON + 300], calls)
    assert calls == [] and not list(tmp_path.iterdir())


def test_failed_run_is_recorded_as_failed(tmp_path):
    calls = []
    drive(tmp_path, FakeLock(True), [NOON, NOON, NOON + 300, NOON + 300], calls, reason="command_failed")
    assert (heartbeat(tmp_path)["status"], heartbeat(tmp_path)["reason"]) == ("failed", "command_failed")


def test_a_replacement_instance_does_not_rerun_the_slot_the_dead_holder_started(tmp_path):
    calls = []
    drive(tmp_path, FakeLock(True), [NOON, NOON], calls)  # baseline only

    def dies(command, timeout, lock=None):
        calls.append(command.name)
        raise KeyboardInterrupt

    clock = iter([NOON + 300, NOON + 300])
    with pytest.raises(KeyboardInterrupt):
        runner.main(env(tmp_path), declared=["job@5m"], lock=FakeLock(True), clock=lambda: next(clock),
                    sleep=lambda _s: None, run=dies, max_ticks=1)
    # the second instance takes over the lock against the same state directory, same slot
    drive(tmp_path, FakeLock(True), [NOON + 305, NOON + 305], calls)
    assert calls == ["job"]
    assert (heartbeat(tmp_path)["status"], heartbeat(tmp_path)["reason"]) == ("failed", "unexpected_error")


def test_state_survives_a_restart_without_a_second_run(tmp_path):
    calls = []
    drive(tmp_path, FakeLock(True), [NOON, NOON, NOON + 300, NOON + 300], calls)
    drive(tmp_path, FakeLock(True), [NOON + 310, NOON + 310], calls)
    assert calls == ["job"]


@pytest.mark.parametrize("commands", ["job@4m", "job --flag", "Job", "job,job"])
def test_invalid_declaration_runs_nothing_and_reports_config_invalid(tmp_path, commands):
    calls = []
    assert drive(tmp_path, FakeLock(True), [NOON, NOON], calls, commands=commands) == 1
    assert calls == [] and heartbeat(tmp_path)["reason"] == "config_invalid"


def test_an_invalid_replacement_reports_only_while_it_holds_the_lock(tmp_path):
    calls = []
    assert drive(tmp_path, FakeLock(False), [NOON, NOON], calls, commands="job@4m") == 1
    assert not list(tmp_path.iterdir())  # the old holder's heartbeat is not overwritten


def test_invalid_app_name_is_refused(tmp_path):
    bad = {"SCHEDULER_APP_NAME": "../x", "SCHEDULER_STATE_DIR": str(tmp_path)}
    assert runner.main(bad, declared=["job"], lock=FakeLock(True), max_ticks=0) == 2


def run_from_settings(tmp_path, calls):
    clock = iter([NOON, NOON, NOON + 300, NOON + 300])

    def run(command, timeout, lock=None):
        calls.append(command.name)
        return "success"

    return runner.main(env(tmp_path), lock=FakeLock(True), clock=lambda: next(clock), sleep=lambda _s: None,
                       run=run, max_ticks=2)


def test_the_commands_come_from_the_apps_settings_and_nothing_else_runs(tmp_path, settings):
    settings.SCHEDULED_COMMANDS = ["alpha@5m", "beta@5m"]
    settings.UNLISTED_COMMAND = "gamma"  # exists as an idea in the app, but is not listed
    calls = []
    assert run_from_settings(tmp_path, calls) == 0
    assert calls == ["alpha", "beta"]
    state = json.loads((tmp_path / "scheduler-state.json").read_text())["commands"]
    assert set(state) == {"alpha", "beta"}


@pytest.mark.parametrize("value", [None, [], ()])
def test_no_declared_commands_runs_nothing_and_stays_healthy(tmp_path, settings, value):
    settings.SCHEDULED_COMMANDS = value
    calls = []
    assert run_from_settings(tmp_path, calls) == 0 and calls == []
    assert heartbeat(tmp_path)["status"] == "ok"


@pytest.mark.parametrize("value", [{"job": "5m"}, 5, ["job", 3], ["job;x"]])
def test_a_malformed_setting_reports_config_invalid(tmp_path, settings, value):
    settings.SCHEDULED_COMMANDS = value
    calls = []
    assert run_from_settings(tmp_path, calls) == 1 and calls == []
    assert heartbeat(tmp_path)["reason"] == "config_invalid"


class FakeProcess:
    def __init__(self, returncode=0, hang=False):
        self.returncode = returncode
        self.hang = hang
        self.killed = False

    def wait(self, timeout=None):
        if self.killed:
            return self.returncode
        if self.hang:
            raise subprocess.TimeoutExpired("x", timeout)
        return self.returncode

    def kill(self):
        self.killed = True


class Ticker:
    """Monotonic clock that advances one second per read."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        self.now += 1.0
        return self.now


def test_execute_maps_outcomes_to_reason_codes():
    daily = Command("job", None)
    assert runner.execute(daily, 60, popen=lambda *a, **k: FakeProcess(0)) == "success"
    assert runner.execute(daily, 60, popen=lambda *a, **k: FakeProcess(3)) == "command_failed"

    def broken(*a, **k):
        raise OSError("no python")

    assert runner.execute(daily, 60, popen=broken) == "unexpected_error"
    hung = FakeProcess(hang=True)
    assert runner.execute(daily, 5, popen=lambda *a, **k: hung, poll=1, monotonic=Ticker()) == "command_timeout"
    assert hung.killed


def test_execute_runs_manage_py_with_the_bare_name_and_bounds_an_interval_command():
    seen = {}

    def popen(args):
        seen["args"] = args
        return FakeProcess(0)

    runner.execute(Command("job", 5), 1800, popen=popen)
    assert seen["args"][1:] == ["manage.py", "job"]
    hung = FakeProcess(hang=True)
    ticker = Ticker()
    assert runner.execute(Command("job", 5), 1800, popen=lambda *a, **k: hung, poll=100, monotonic=ticker) == "command_timeout"
    assert 300 < ticker.now < 1000  # stopped at the 300 s interval bound, not the 1800 s default


def test_a_command_is_killed_when_the_lock_is_lost_and_not_retaken():
    lock = FakeLock(False)
    hung = FakeProcess(hang=True)
    assert runner.execute(Command("job", None), 1800, lock=lock, popen=lambda *a, **k: hung, poll=1,
                          monotonic=Ticker()) == "unexpected_error"
    assert hung.killed


def test_a_command_keeps_running_while_the_lock_is_held():
    lock = FakeLock(True)
    process = FakeProcess(hang=True)
    ticker = Ticker()
    assert runner.execute(Command("job", None), 6, lock=lock, popen=lambda *a, **k: process, poll=1,
                          monotonic=ticker) == "command_timeout"


def test_a_real_subprocess_is_killed_when_the_lock_disappears():
    lock = FakeLock(False)
    code = "import time; time.sleep(60)"
    command = Command("job", None)
    started = []

    def popen(args):
        process = subprocess.Popen([sys.executable, "-c", code])
        started.append(process)
        return process

    assert runner.execute(command, 600, lock=lock, popen=popen, poll=0.2) == "unexpected_error"
    assert started[0].poll() is not None  # no orphan left running


def test_lock_key_is_stable_positive_and_per_app():
    assert runner.lock_key("a") == runner.lock_key("a") != runner.lock_key("b")
    assert 0 < runner.lock_key("a") < 2 ** 63


@pytest.mark.django_db(transaction=True)
def test_only_one_database_session_holds_the_advisory_lock():
    other = connections.create_connection("default")
    key = runner.lock_key("lock-test")
    first = runner.PostgresAdvisoryLock(key)
    second = runner.PostgresAdvisoryLock(key, connection=other)
    try:
        assert first.ensure() is True
        assert second.ensure() is False
        assert first.ensure() is True  # still the owner: the server confirms it
        first._db().close()  # the holder's session dies and the lock goes with it
        assert second.ensure() is True
        assert first.ensure() is False  # reconnected silently, but another session owns it now
    finally:
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock_all()")
        other.close()
        with first._db().cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock_all()")


@pytest.mark.django_db(transaction=True)
def test_two_real_instances_sharing_state_run_a_slot_once(tmp_path):
    other = connections.create_connection("default")
    key = runner.lock_key("two-instances")
    first = runner.PostgresAdvisoryLock(key)
    second = runner.PostgresAdvisoryLock(key, connection=other)
    calls = []

    def run(command, timeout, lock=None):
        calls.append(command.name)
        return "success"

    def tick(lock, times):
        clock = iter(times)
        runner.main(env(tmp_path), declared=["job@5m"], lock=lock, clock=lambda: next(clock),
                    sleep=lambda _s: None, run=run, max_ticks=1)

    try:
        tick(first, [NOON, NOON])                    # holder baselines
        tick(second, [NOON + 300, NOON + 300])       # standby: refused, runs nothing, writes nothing
        assert calls == []
        tick(first, [NOON + 300, NOON + 300])        # holder runs the slot
        first._db().close()                          # holder dies; the standby takes over the same state
        tick(second, [NOON + 301, NOON + 301])       # same slot: not run again
        assert calls == ["job"]
    finally:
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock_all()")
        other.close()
        with first._db().cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock_all()")
