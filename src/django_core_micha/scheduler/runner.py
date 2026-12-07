"""Scheduler process: one advisory lock per app, a 30-second tick, one heartbeat file.

Environment:
  SCHEDULER_APP_NAME        app token, ``[a-z][a-z0-9_-]*``; names the heartbeat ``scheduled-<app>.json``
  (setting) SCHEDULED_COMMANDS  the app's declared set in its Django settings, see ``declaration.py``;
                            nothing outside that list is ever run
  SCHEDULER_STATE_DIR       directory for the heartbeat and the run state (default /var/run/scheduler)
  SCHEDULER_COMMAND_TIMEOUT per-command limit in seconds (default 1800; interval commands get at most their interval)

Only the lock holder runs commands and writes the heartbeat; a second instance waits and
takes over when the holder is gone, so replicas and overlapping redeploys never run a
command twice.
"""
import hashlib
import os
import re
import subprocess
import sys
import time

from . import engine
from .declaration import DeclarationError, parse

APP_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
TICK_SECONDS = 30
DEFAULT_TIMEOUT_SECONDS = 1800


def lock_key(app):
    """Stable positive 63-bit advisory-lock key for one app."""
    digest = hashlib.sha256(f"django_core_micha.scheduler:{app}".encode()).digest()
    return int.from_bytes(digest[:8], "big") >> 1


class PostgresAdvisoryLock:
    """Session-level advisory lock on the default database connection."""

    def __init__(self, key, connection=None):
        self.key = key
        self.held = False
        self._connection = connection

    def _db(self):
        if self._connection is None:
            from django.db import connection
            self._connection = connection
        return self._connection

    def ensure(self):
        """True while this process holds the lock; reacquires after a lost connection."""
        db = self._db()
        try:
            with db.cursor() as cursor:
                if self.held:
                    # Django reconnects silently, so ask the server whether THIS session still owns the lock.
                    cursor.execute(
                        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objsubid = 1 "
                        "AND pid = pg_backend_pid() AND classid::bigint = %s AND objid::bigint = %s",
                        [self.key >> 32, self.key & 0xFFFFFFFF])
                    self.held = cursor.fetchone()[0] > 0
                if not self.held:
                    cursor.execute("SELECT pg_try_advisory_lock(%s)", [self.key])
                    self.held = bool(cursor.fetchone()[0])
        except Exception:
            db.close()
            self.held = False
        return self.held


LOCK_POLL_SECONDS = 5


def _stop(process):
    process.kill()
    process.wait()


def execute(command, timeout, *, lock=None, popen=subprocess.Popen, poll=LOCK_POLL_SECONDS,
            monotonic=time.monotonic):
    """Run ``python manage.py <name>`` and return a reason code.

    While the command runs the lock is re-checked every ``poll`` seconds. If this process loses
    it and cannot take it back, the command is killed and reported as ``unexpected_error``, so a
    replacement holder never overlaps a command that is still running (at most one poll interval).
    """
    limit = timeout if command.interval_minutes is None else min(timeout, command.interval_minutes * 60)
    try:
        process = popen([sys.executable, "manage.py", command.name])
    except Exception as exc:
        print(f"scheduler: could not start {command.name}: {exc}", file=sys.stderr, flush=True)
        return "unexpected_error"
    deadline = monotonic() + limit
    while True:
        try:
            process.wait(timeout=max(0.0, min(poll, deadline - monotonic())))
            break
        except subprocess.TimeoutExpired:
            pass
        if monotonic() >= deadline:
            _stop(process)
            return engine.TIMEOUT_REASON
        if lock is not None and not lock.ensure():
            _stop(process)
            return "unexpected_error"
    return "success" if process.returncode == 0 else "command_failed"


def declared_setting():
    from django.conf import settings
    return getattr(settings, "SCHEDULED_COMMANDS", None)


def main(env=None, *, declared=None, lock=None, clock=time.time, sleep=time.sleep, run=execute, max_ticks=None):
    """``declared`` overrides the ``SCHEDULED_COMMANDS`` setting (tests only)."""
    env = os.environ if env is None else env
    app = env.get("SCHEDULER_APP_NAME", "")
    state_dir = env.get("SCHEDULER_STATE_DIR", "/var/run/scheduler")
    if not APP_RE.fullmatch(app):
        print("scheduler: SCHEDULER_APP_NAME is missing or invalid", file=sys.stderr, flush=True)
        return 2
    invalid = False
    commands = []
    timeout = DEFAULT_TIMEOUT_SECONDS
    try:
        timeout = int(env.get("SCHEDULER_COMMAND_TIMEOUT", DEFAULT_TIMEOUT_SECONDS))
        if timeout < 1:
            raise ValueError("timeout must be positive")
        commands = parse(declared_setting() if declared is None else declared)
    except (DeclarationError, ValueError) as exc:
        # Nothing runs. The process stays up and reports `config_invalid` once it holds the lock, so a
        # rolling deploy cannot have its failure overwritten by the old holder, and no restart loop starts.
        print(f"scheduler: invalid configuration: {exc}", file=sys.stderr, flush=True)
        invalid = True
    if lock is None:
        lock = PostgresAdvisoryLock(lock_key(app))
    ticks = 0
    while max_ticks is None or ticks < max_ticks:
        ticks += 1
        if lock.ensure():
            if invalid:
                engine.write_heartbeat(state_dir, app, {
                    "result_version": 1, "status": "failed", "last_attempt": clock(),
                    "last_success": engine.previous_success(state_dir, app), "skipped_since": None,
                    "reason": "config_invalid"})
            else:
                state = engine.load_state(state_dir)
                engine.tick(commands, state, clock(), lambda command: run(command, timeout, lock=lock),
                            persist=lambda current: engine.save_state(state_dir, current))
                engine.save_state(state_dir, state)
                engine.write_heartbeat(state_dir, app, engine.heartbeat(
                    app, state, clock(), engine.previous_success(state_dir, app)))
        sleep(TICK_SECONDS)
    return 1 if invalid else 0
