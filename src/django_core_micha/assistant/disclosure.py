"""Server-owned release checks and locally masked provider payloads.

Replay records contain provenance only. Name mappings are private delivery data and
must not be included in a provider request or imported from replay.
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


@dataclass(frozen=True)
class ProtectedPayload:
    category: str
    release_id: object = field(repr=False)
    source_version: object = field(repr=False)
    value: object = field(repr=False)


@dataclass(frozen=True)
class ProtectedCategory:
    profile: str
    fields: object = None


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


def release_allowed(user, chat, category, release_id, source_version):
    """Return true only for the configured server callback's literal True."""
    try:
        checker = settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK
        return checker(user, chat, category, release_id, source_version) is True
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


class DisclosureSession:
    def __init__(self, user, chat=None):
        self.user = user
        self.chat = chat
        self._releases = {}
        self._names = []

    @property
    def active(self):
        return bool(self._releases)

    @property
    def releases(self):
        return tuple(self._releases)

    @property
    def names(self):
        return tuple((release, MappingProxyType(dict(names))) for release, names in self._names)

    def add_replay(self, releases):
        try:
            records = tuple(releases)
            if not all(type(record) is Release for record in records):
                raise ValueError
            self._releases.update(dict.fromkeys(records))
        except Exception:
            raise DriverError("protected_content_unavailable") from None

    def add_replay_names(self, names):
        self._names.extend(names)

    async def recheck(self):
        try:
            for record in self._releases:
                if not await sync_to_async(release_allowed)(self.user, self.chat, record.category,
                        record.release_id, record.source_version):
                    raise ValueError
                _, profile = await sync_to_async(_profile)(record.category)
                if (profile.id, profile.revision, profile.version) != (
                        record.profile_id, record.profile_revision, record.profile_version):
                    raise ValueError
        except Exception:
            raise DriverError("protected_content_unavailable") from None

    async def prepare(self, value):
        try:
            return await self._prepare(value)
        except Exception:
            raise DriverError("protected_content_unavailable") from None

    async def _prepare(self, value):
        if isinstance(value, ProtectedPayload):
            from .masking import mask_value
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
            field_types = tuple(sorted((config.fields or {}).items()))
            scope = (settings.DCM_AI_POLICY_APP_ID, settings.DCM_AI_POLICY_ENVIRONMENT,
                     getattr(self.user, "pk", None), getattr(self.chat, "pk", None), record,
                     field_types, hashlib.sha256(canonical.encode()).digest())
            with _lock:
                cached = _cache.get(scope)
                if cached is not None:
                    _cache.move_to_end(scope)
            if cached is None:
                masked, names = await mask_value(value.value, profile, fields=config.fields)
                # Round-trip both validates the output and prevents shared mutable cache state.
                cached = (json.dumps(masked, ensure_ascii=False, allow_nan=False), dict(names))
                with _lock:
                    _cache[scope] = cached
                    _cache.move_to_end(scope)
                    while len(_cache) > _CACHE_LIMIT:
                        _cache.popitem(last=False)
            self._releases[record] = None
            self._names.append((record, dict(cached[1])))
            await self.recheck()
            return json.loads(cached[0])
        if isinstance(value, dict):
            return {key: await self._prepare(item) for key, item in value.items()}
        if isinstance(value, list):
            return [await self._prepare(item) for item in value]
        if isinstance(value, tuple):
            return [await self._prepare(item) for item in value]
        return value
