"""Server-owned release checks and locally masked provider payloads.

Replay records contain provenance only. Name mappings are private delivery data and
must not be included in a provider request or imported from replay.

Masking is Standard only: protected payloads are masked field by field (see ``masking_selected``), and every
session resolves its workload and route against the app's declared masking capability first. A session
that cannot be resolved refuses, it never discloses unmasked.
"""
import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass, field
from threading import Lock
from types import MappingProxyType

from asgiref.sync import sync_to_async
from django.conf import settings

from .drivers.base import DriverError


@dataclass(frozen=True)
class ProtectedInputSpec:
    category: str
    release_id: object = field(repr=False)
    source_version: object = field(repr=False)
    message_kind: object = None
    exclude_message: bool = False
    exclude_context: tuple = ()


@dataclass(frozen=True)
class ProtectedPayload:
    category: str
    release_id: object = field(repr=False)
    source_version: object = field(repr=False)
    value: object = field(repr=False)
    rules: object = field(default=None, repr=False)
    exclusions: object = field(default=None, repr=False)


@dataclass(frozen=True)
class FieldSelection:
    category: str
    content: dict = field(default_factory=dict)
    sources: dict = field(default_factory=dict)
    exclude_content: tuple = ()
    exclude_sources: tuple = ()


@dataclass(frozen=True)
class ProtectedCategory:
    profile: str
    fields: object = None
    exclusions: tuple = ()


@dataclass(frozen=True)
class Release:
    category: str
    release_id: object
    source_version: object
    profile_id: object
    profile_revision: object
    profile_version: object


def contains_protected(value):
    if isinstance(value, ProtectedPayload):
        return True
    if isinstance(value, dict):
        return any(contains_protected(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(contains_protected(item) for item in value)
    return False


def _release_decision(user, chat, category, release_id, source_version):
    checker = settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK
    decision = checker(user, chat, category, release_id, source_version)
    if type(decision) is not bool:
        raise ValueError
    return decision


def release_allowed(user, chat, category, release_id, source_version):
    """Return true only for the configured server callback's literal True."""
    try:
        return _release_decision(user, chat, category, release_id, source_version)
    except Exception:
        return False


_cache = OrderedDict()
_lock = Lock()
_CACHE_LIMIT = 128


def _profile(category):
    from django_core_micha.ai_policy.masking import get_masking_profile
    config = settings.DCM_ASSISTANT_PROTECTED_CATEGORIES[category]
    if not isinstance(config, ProtectedCategory):
        raise ValueError
    profile = get_masking_profile(config.profile)
    if (profile is None or profile.id != config.profile
            or type(profile.revision) is not int or not 0 < profile.revision <= 2147483647
            or type(profile.version) is not int or not 0 < profile.version <= 2147483647):
        raise ValueError
    return config, profile


def check_replay_profile(record):
    _, profile = _profile(record.category)
    if (profile.id, profile.revision, profile.version) != (
            record.profile_id, record.profile_revision, record.profile_version):
        raise ValueError


class DisclosureSession:
    def __init__(self, user, chat=None, *, workload=None, route=None):
        self.user = user
        self.chat = chat
        self._releases = {}
        self._required = set()
        self._withdrawn = set()
        self._profile_only = {}
        self._names = []
        self.workload, self.route = workload, route
        self._mode = None

    def mode(self):
        """The masking mode of this workload and route (always Standard); a refusal when it cannot be resolved."""
        from .masking_modes import resolve_workload_mode
        try:
            mode = resolve_workload_mode(self.workload, self.route)
            if self._mode is not None and self._mode != mode:
                raise ValueError
            self._mode = mode
            return mode
        except Exception:
            raise DriverError("protected_content_unavailable") from None

    async def prepare_tool_content(self, value, selections):
        """Chat tool output: the tool's mandatory field rules are applied to the prepared value."""
        from .masking_modes import parse_structured, validate_exclusions
        from .masking_selected import mask_selected, rules_overlap, selected_present
        try:
            self.mode()
            selections = tuple(selections)
            for index, one in enumerate(selections):
                if any(rules_overlap({path: None}, one.content) for path in validate_exclusions(one.exclude_content)):
                    raise ValueError
                if any(rules_overlap(one.content, other.content) for other in selections[index + 1:]):
                    raise ValueError
            original = value
            value, serialized = parse_structured(value)
            changed = contains_protected(value)
            result = await self._prepare(value)
            for one in selections:
                if not one.content or not selected_present(result, one.content):
                    continue
                _, profile = await sync_to_async(_profile)(one.category)
                result, _ = await mask_selected(result, profile, rules=one.content,
                                                exclusions=one.exclude_content, strict=True)
                changed = True
            await self.recheck()
            if not changed:
                return original
            if serialized or not isinstance(result, str):
                result = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            return result
        except Exception:
            raise DriverError("protected_content_unavailable") from None

    @property
    def active(self):
        # Profile-only records count: their masked text is still sent, so every request is rechecked.
        return bool(self._releases or self._profile_only)

    @property
    def releases(self):
        return tuple(record for record in self._releases if record not in self._withdrawn)

    @property
    def names(self):
        return tuple((release, MappingProxyType(dict(names))) for release, names in self._names)

    def add_replay(self, releases, *, inherited=False):
        try:
            records = tuple(releases)
            if not all(type(record) is Release for record in records):
                raise ValueError
            self._releases.update(dict.fromkeys(records))
            if not inherited:
                self._required.update(records)
        except Exception:
            raise DriverError("protected_content_unavailable") from None

    def add_profile_only(self, records):
        """Records whose masked text stays in the history: profile-checked only, never released or asked for."""
        try:
            records = tuple(records)
            if not all(type(record) is Release for record in records):
                raise ValueError
            self._profile_only.update(dict.fromkeys(records))
        except Exception:
            raise DriverError("protected_content_unavailable") from None

    def add_replay_names(self, names):
        self._names.extend(names)

    async def recheck(self):
        try:
            self.mode()
            for record in tuple(self._profile_only):
                await sync_to_async(check_replay_profile)(record)
            for record in tuple(self._releases):
                await sync_to_async(check_replay_profile)(record)
                if record in self._withdrawn:
                    if record in self._required:
                        raise ValueError
                    continue
                args = (self.user, self.chat, record.category, record.release_id, record.source_version)
                if not await sync_to_async(release_allowed)(*args):
                    # `release_allowed` cannot tell a refusal from a fault of the check. Only an explicit
                    # False of the app's callback, confirmed by a second ask, is a refusal; any other
                    # answer or error stays fail-closed.
                    if record in self._required or await sync_to_async(_release_decision)(*args) is not False:
                        raise ValueError
                    self._withdrawn.add(record)
        except Exception:
            raise DriverError("protected_content_unavailable") from None

    async def prepare(self, value):
        try:
            return await self._prepare(value)
        except Exception:
            raise DriverError("protected_content_unavailable") from None

    async def _prepare(self, value):
        if isinstance(value, ProtectedPayload):
            from .masking_modes import CAPABILITY_SCHEMA, validate_exclusions
            from .masking_selected import mask_selected
            mode = self.mode()
            if not isinstance(value.category, str) or not value.category:
                raise ValueError
            if any(type(identifier) not in (str, int) or identifier == ""
                   for identifier in (value.release_id, value.source_version)):
                raise ValueError
            if contains_protected(value.value):
                raise ValueError
            if not await sync_to_async(release_allowed)(self.user, self.chat, value.category,
                    value.release_id, value.source_version):
                raise ValueError
            config, profile = await sync_to_async(_profile)(value.category)
            record = Release(value.category, value.release_id, value.source_version,
                             profile.id, profile.revision, profile.version)
            canonical = json.dumps(value.value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
            rules = config.fields if value.rules is None else value.rules
            field_types = tuple(sorted((rules or {}).items()))
            exclusions = validate_exclusions(value.exclusions if value.exclusions is not None else config.exclusions)
            scope = (settings.DCM_AI_POLICY_APP_ID, settings.DCM_AI_POLICY_ENVIRONMENT,
                     getattr(self.user, "pk", None), getattr(self.chat, "pk", None), record,
                     field_types, hashlib.sha256(canonical.encode()).digest(),
                     mode, CAPABILITY_SCHEMA, tuple(sorted(exclusions)))
            with _lock:
                cached = _cache.get(scope)
                if cached is not None:
                    _cache.move_to_end(scope)
            if cached is None:
                masked, names = await mask_selected(value.value, profile, rules=rules,
                                                    exclusions=exclusions, strict=True)
                # Round-trip both validates the output and prevents shared mutable cache state.
                cached = (json.dumps(masked, ensure_ascii=False, allow_nan=False), dict(names))
                with _lock:
                    _cache[scope] = cached
                    _cache.move_to_end(scope)
                    while len(_cache) > _CACHE_LIMIT:
                        _cache.popitem(last=False)
            self._releases[record] = None
            self._required.add(record)
            self._names.append((record, dict(cached[1])))
            await self.recheck()
            return json.loads(cached[0])
        if isinstance(value, dict):
            return {key: await self._prepare(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [await self._prepare(item) for item in value]
        return value


def open_session(user, chat=None, *, workload=None, route=None):
    """Create a session for a workload and route; its mode resolves against the declared masking capability."""
    return DisclosureSession(user, chat, workload=workload, route=route)
