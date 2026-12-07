"""Slot arithmetic, per-command state and the app heartbeat. No Django, no database.

A command is due when its current slot is newer than the last slot it started for. After an
outage only the current slot runs, once, late; the backlog is never replayed. A slot counts as
started before its command runs, so it runs at most once. A command seen for the first time
is only baselined and waits for its next slot (a new command is not a missing run).

The host job that reads the heartbeat must allow ``max_age_sec`` above the longest command
timeout plus one tick, because the heartbeat is refreshed between commands, not during one.
"""
import json
import os
import tempfile
from pathlib import Path

DAILY_OFFSET_SECONDS = 4 * 3600
DAY_SECONDS = 86400
STATE_FILE = "scheduler-state.json"
TIMEOUT_REASON = "command_timeout"


def slot_of(command, now):
    """Index of the slot that contains ``now`` (UTC)."""
    if command.interval_minutes is None:
        return int((now - DAILY_OFFSET_SECONDS) // DAY_SECONDS)
    return int(now // (command.interval_minutes * 60))


def load_state(state_dir):
    try:
        data = json.loads((Path(state_dir) / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    commands = data.get("commands") if isinstance(data, dict) else None
    return commands if isinstance(commands, dict) else {}


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, separators=(",", ":"))
            stream.write("\n")
        os.chmod(name, 0o644)
        os.replace(name, path)
    except Exception:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise


def save_state(state_dir, commands):
    _write_json(Path(state_dir) / STATE_FILE, {"commands": commands})


def tick(commands, state, now, run, persist=None):
    """Run every due command once; ``run(command)`` returns a reason code (``success`` or a failure).

    Mutates and returns ``state`` (name -> {slot, ok, reason}). Commands that left the
    declared set are dropped from the state. ``persist(state)`` is called after each run,
    so a crash between two commands never replays the one that finished.
    """
    declared = {command.name for command in commands}
    for name in [name for name in state if name not in declared]:
        del state[name]
    for command in commands:
        slot = slot_of(command, now)
        entry = state.get(command.name)
        interval = command.interval_minutes
        if entry is None or entry.get("interval", "unset") != interval:
            # First sighting, or the cadence changed (slot numbers of the two cadences are not comparable).
            state[command.name] = {"slot": slot, "interval": interval, "ok": True, "reason": "success"}
        elif entry["slot"] < slot:
            # The slot is recorded as started (and failed) BEFORE the command runs: a scheduler that
            # dies mid-run, or a replacement taking over its lock, never runs the same slot again and
            # the heartbeat stays red until the next slot succeeds.
            state[command.name] = {"slot": slot, "interval": interval, "ok": False, "reason": "unexpected_error"}
            if persist is not None:
                persist(state)
            reason = run(command)
            state[command.name] = {"slot": slot, "interval": interval, "ok": reason == "success", "reason": reason}
            if persist is not None:
                persist(state)
    return state


def heartbeat(app, state, now, previous_success):
    """The W3 record for the whole app: worst latest result over its commands."""
    failed = [entry for entry in state.values() if not entry["ok"]]
    if failed:
        reasons = {entry["reason"] for entry in failed}
        status = "failed"
        reason = next((code for code in (TIMEOUT_REASON, "command_failed") if code in reasons), "unexpected_error")
    else:
        status, reason = "ok", "success"
    return {
        "result_version": 1,
        "status": status,
        "last_attempt": now,
        "last_success": now if status == "ok" else previous_success,
        "skipped_since": None,
        "reason": reason,
    }


def write_heartbeat(state_dir, app, record):
    _write_json(Path(state_dir) / f"scheduled-{app}.json", record)


def previous_success(state_dir, app):
    try:
        value = json.loads((Path(state_dir) / f"scheduled-{app}.json").read_text(encoding="utf-8")).get("last_success")
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
