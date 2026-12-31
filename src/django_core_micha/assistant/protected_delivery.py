"""Private, authenticated restoration at the recipient delivery boundary."""
import base64
import hashlib
import hmac
import json
import re
from dataclasses import asdict

from cryptography.fernet import Fernet
from django.conf import settings

from .disclosure import ProtectedCategory, Release, release_allowed

_TOKEN = re.compile(r"\[NAME_[0-9a-f]{32}\]")
_FIELDS = {"category", "release_id", "source_version", "profile_id", "profile_revision", "profile_version"}


def mask_known_names(text, names):
    tokens = {name: token for _, mapping in names for token, name in mapping.items()}
    if not tokens:
        return text, ()
    alternatives = "|".join(re.escape(name) for name in sorted(tokens, key=len, reverse=True))
    pattern = re.compile(rf"{_TOKEN.pattern}|(?<!\w)(?:{alternatives})(?!\w)")
    text = pattern.sub(lambda match: tokens.get(match.group(), match.group()), text)
    present = set(_TOKEN.findall(text))
    return text, tuple((receipt, {token: name for token, name in mapping.items() if token in present})
                       for receipt, mapping in names)


def _storable(value):
    return "\x00" not in value and not any(0xD800 <= ord(char) <= 0xDFFF for char in value)


def model_wrote_text(candidate, raw_text):
    """True when the model itself wrote the hook text.

    Accepted: a literal part of the raw answer, or equal, whole, to one top-level string value of the raw
    answer parsed as one JSON object. A decoded value that cannot be stored or sent (NUL, lone surrogate)
    is refused.
    """
    if candidate in raw_text:
        return True
    try:
        parsed = json.loads(raw_text)
    except (ValueError, RecursionError):
        return False
    return (isinstance(parsed, dict) and _storable(candidate)
            and any(isinstance(value, str) and value == candidate for value in parsed.values()))


def _cipher():
    key = hmac.new(settings.SECRET_KEY.encode(), b"dcm-assistant-protected-delivery-v1", hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _record(value):
    if isinstance(value, Release):
        value = asdict(value)
    if not isinstance(value, dict) or set(value) != _FIELDS:
        raise ValueError("invalid receipt")
    if not all(isinstance(value[k], str) and value[k] for k in ("category", "profile_id")):
        raise ValueError("invalid receipt")
    if any(type(value[k]) is not int or not 0 < value[k] <= 2147483647 for k in ("profile_revision", "profile_version")):
        raise ValueError("invalid receipt")
    json.dumps(value, allow_nan=False)
    return value


def replay_records(receipts):
    if not isinstance(receipts, list):
        raise ValueError("invalid replay")
    records = tuple(Release(**_record(item)) for item in receipts)
    if any(type(value) not in (str, int) or value == ""
           for record in records for value in (record.release_id, record.source_version)):
        raise ValueError("invalid identifier")
    return records


def encode_names(turn_id, chat_id, names):
    """Encrypt DisclosureSession.names; empty maps need no stored ciphertext."""
    entries, seen = [], {}
    for receipt, mapping in names:
        receipt = _record(receipt)
        for token, original in mapping.items():
            if not isinstance(token, str) or not _TOKEN.fullmatch(token) or not isinstance(original, str) or not original:
                raise ValueError("invalid name mapping")
            if token in seen:
                if seen[token] != (original, receipt):
                    raise ValueError("conflicting name mapping")
                continue
            seen[token] = (original, receipt)
            entries.append({"token": token, "name": original, "receipt": receipt})
    if not entries:
        return ""
    value = {"schema": 1, "turn": str(turn_id), "chat": str(chat_id), "entries": entries}
    return _cipher().encrypt(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()).decode()


def replay_names(turn, chat):
    """Decode only mappings bound to this turn and its stored receipts."""
    if not turn.protected_names:
        return ()
    receipts = [_record(item) for item in turn.protected_replay]
    data = json.loads(_cipher().decrypt(turn.protected_names.encode()).decode())
    if (not isinstance(data, dict) or set(data) != {"schema", "turn", "chat", "entries"}
            or type(data["schema"]) is not int or data["schema"] != 1
            or data["turn"] != str(turn.pk) or data["chat"] != str(chat.pk)
            or str(turn.chat_id) != str(chat.pk) or not isinstance(data["entries"], list)):
        raise ValueError("invalid protected mapping")
    names = []
    seen = set()
    for entry in data["entries"]:
        if not isinstance(entry, dict) or set(entry) != {"token", "name", "receipt"}:
            raise ValueError("invalid protected mapping")
        token, name, receipt = entry["token"], entry["name"], _record(entry["receipt"])
        if (not isinstance(token, str) or not _TOKEN.fullmatch(token) or token in seen
                or not isinstance(name, str) or not name or receipt not in receipts):
            raise ValueError("invalid protected mapping")
        seen.add(token)
        names.append((Release(**receipt), {token: name}))
    return tuple(names)

def display_text(turn, viewer, chat):
    """Return masked text whenever storage or current authority cannot be verified."""
    text = turn.assistant_text
    try:
        if not getattr(viewer, "is_authenticated", False) or str(turn.chat_id) != str(chat.pk):
            return text
        replay = turn.protected_replay
        if not isinstance(replay, list) or not isinstance(turn.protected_names, str) or not turn.protected_names:
            return text
        receipts = [_record(item) for item in replay]
        data = json.loads(_cipher().decrypt(turn.protected_names.encode()).decode())
        if not isinstance(data, dict) or set(data) != {"schema", "turn", "chat", "entries"} or type(data["schema"]) is not int or data["schema"] != 1 or data["turn"] != str(turn.pk) or data["chat"] != str(chat.pk) or not isinstance(data["entries"], list):
            return text
        from django_core_micha.ai_policy.masking import get_masking_profile
        replacements = {}
        for entry in data["entries"]:
            if not isinstance(entry, dict) or set(entry) != {"token", "name", "receipt"}:
                return text
            token, name, receipt = entry["token"], entry["name"], _record(entry["receipt"])
            if not isinstance(token, str) or not _TOKEN.fullmatch(token) or token in replacements or not isinstance(name, str) or not name or receipt not in receipts:
                return text
            replacements[token] = None
            category = getattr(settings, "DCM_ASSISTANT_PROTECTED_CATEGORIES", {}).get(receipt["category"])
            if not isinstance(category, ProtectedCategory) or category.profile != receipt["profile_id"]:
                continue
            profile = get_masking_profile(receipt["profile_id"])
            # Stored turns carry the revision and version of the publication they were made under; the
            # built-in profile is matched by id and its restorable person_name only.
            if (profile is not None and profile.id == receipt["profile_id"] and profile.types.get("person_name") is True and release_allowed(viewer, chat, receipt["category"], receipt["release_id"], receipt["source_version"])):
                replacements[token] = name
        return _TOKEN.sub(lambda m: replacements.get(m.group()) or m.group(), text)
    except Exception:
        return text
