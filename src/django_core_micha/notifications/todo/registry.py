"""Code-first registry for provider-derived todo types."""
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Iterable


@dataclass(frozen=True)
class TodoPolicy:
    """App-resolved policy for a seed; lead_days=None uses the type default.

    Resolve policy in the provider, preferably in batches, before emitting seeds.
    A zero lead is meaningful and does not fall back to an override.
    """

    enabled: bool = True
    lead_days: int | None = None


@dataclass(frozen=True)
class TodoSeed:
    """One candidate. Use a stable persisted notifiable per occurrence for independent state."""

    type_key: str
    recipient: Any
    content: dict
    notifiable: Any | None = None
    scope: Any | None = None
    due_base_resolver: Callable[[str], Any] | None = None
    has_due_time: bool = False
    policy: TodoPolicy | None = None
    # Category whose choice decides about e-mail and push; None means "todo". It may
    # change between two runs.
    level: str | None = None


@dataclass(frozen=True)
class TodoTypeConfig:
    """Materialization and delivery configuration for one registered todo type.

    The optional hooks are used by the daily run only:

    - ``group_key(user, notification)``: reminders with an equal value count together
      for the thresholds.
    - ``sent_thresholds(user, notifications, channel)``: thresholds (``"t1"`` to
      ``"t3"``) already sent for this group under another identity.
    - ``send_once``: a group is sent once per channel, whatever thresholds follow.
    - ``is_dismissed(user, recipient)``: True leaves the reminder out.
    - ``may_send(user, recipient, channel, now)``: last check directly before sending;
      ``now`` is the time the run was started for.
    """

    type_key: str
    due: str | None = None
    remind_before: str | None = None
    severity: str | None = None
    persist_until_done: bool = False
    always_visible: bool = False
    lead_adjustable: bool = False
    retain_stale_overlays: bool = False
    group_key: Callable[[Any, Any], Any] | None = None
    sent_thresholds: Callable[[Any, list, str], Iterable[str]] | None = None
    send_once: bool = False
    is_dismissed: Callable[[Any, Any], bool] | None = None
    may_send: Callable[[Any, Any, str, datetime], bool] | None = None


TodoProviderFn = Callable[[Any, datetime], Iterable[TodoSeed]]
CandidateUsersFn = Callable[[datetime], Iterable[Any]]

_PROVIDERS: dict[str, TodoProviderFn] = {}
_CONFIGS: dict[str, TodoTypeConfig] = {}
_CANDIDATE_USERS: dict[str, CandidateUsersFn] = {}


def register_todo_provider(type_key: str, provider_fn: TodoProviderFn, *, config: TodoTypeConfig, candidate_users_fn: CandidateUsersFn | None = None) -> None:
    """Register or replace a type's provider and configuration."""

    if config.type_key != type_key:
        raise ValueError("TodoTypeConfig.type_key must match the registered type key")
    _PROVIDERS[type_key] = provider_fn
    _CONFIGS[type_key] = config
    if candidate_users_fn is None:
        _CANDIDATE_USERS.pop(type_key, None)
    else:
        _CANDIDATE_USERS[type_key] = candidate_users_fn


def get_todo_provider(type_key: str) -> TodoProviderFn:
    try:
        return _PROVIDERS[type_key]
    except KeyError as exc:
        raise LookupError(f"Unknown todo provider: {type_key}") from exc


def get_todo_config(type_key: str) -> TodoTypeConfig:
    try:
        return _CONFIGS[type_key]
    except KeyError as exc:
        raise LookupError(f"Unknown todo type: {type_key}") from exc


def iter_registered_todo_types() -> Iterable[str]:
    return tuple(_PROVIDERS)


def iter_candidate_users_fns() -> Iterable[CandidateUsersFn]:
    return tuple(_CANDIDATE_USERS.values())
