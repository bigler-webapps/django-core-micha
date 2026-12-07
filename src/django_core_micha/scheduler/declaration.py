"""Parse and validate the declared command set.

The app declares its commands in its own Django settings, so a change travels with the
normal app deploy: ``SCHEDULED_COMMANDS = ["send_digest", "poll_mailbox@15m"]``. Entries are
``name`` or ``name@<N>m``. A bare name runs once a day at
04:00 UTC. ``@<N>m`` runs every N minutes on slots aligned to the UTC day; N must be at
least 5 and divide 1440, so a day holds a whole number of slots.
"""
import re
from dataclasses import dataclass

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
CADENCE_RE = re.compile(r"^([1-9][0-9]*)m$")
MIN_INTERVAL_MINUTES = 5
MINUTES_PER_DAY = 1440


class DeclarationError(ValueError):
    """The declared command set is not acceptable; nothing is run."""


@dataclass(frozen=True)
class Command:
    name: str
    interval_minutes: int | None  # None means daily at 04:00 UTC


def parse(spec):
    """Return the commands declared in ``spec``; an empty or missing spec declares none.

    ``spec`` is the app's ``SCHEDULED_COMMANDS`` setting: a list or tuple of entries, or one
    comma-separated string.
    """
    if spec is None:
        return []
    if isinstance(spec, str):
        spec = [part for part in spec.split(",")] if spec.strip() else []
    elif not isinstance(spec, (list, tuple)):
        raise DeclarationError("SCHEDULED_COMMANDS must be a list of entries")
    commands = []
    seen = set()
    for raw in spec:
        if not isinstance(raw, str):
            raise DeclarationError("SCHEDULED_COMMANDS entries must be strings")
        entry = raw.strip()
        if not entry:
            raise DeclarationError("empty entry in the declared command set")
        name, _, cadence = entry.partition("@")
        if not NAME_RE.fullmatch(name):
            raise DeclarationError(f"command name {name!r} is not a bare manage.py subcommand name")
        if name in seen:
            raise DeclarationError(f"command {name!r} is declared twice")
        seen.add(name)
        commands.append(Command(name, _interval(entry, cadence) if "@" in entry else None))
    return commands


def _interval(entry, cadence):
    match = CADENCE_RE.fullmatch(cadence)
    if not match:
        raise DeclarationError(f"cadence in {entry!r} must look like '@15m'")
    minutes = int(match.group(1))
    if minutes < MIN_INTERVAL_MINUTES:
        raise DeclarationError(f"cadence in {entry!r} is below {MIN_INTERVAL_MINUTES} minutes")
    if MINUTES_PER_DAY % minutes:
        raise DeclarationError(f"cadence in {entry!r} must divide 1440 minutes")
    return minutes
