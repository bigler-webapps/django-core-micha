"""Authenticated provider representations for protected chat input."""
import hashlib
import hmac
import json
from dataclasses import asdict

from django.conf import settings

from .disclosure import Release


def _mac(turn, text, release, selection=None):
    key = hmac.new(settings.SECRET_KEY.encode(), b"dcm-assistant-protected-input-v1", hashlib.sha256).digest()
    payload = [str(turn.chat_id), str(turn.pk), turn.sequence, text, release]
    if selection is not None:
        payload.append(selection)
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def selection_digest(category, message_kind, rules, *, mode, exclusions, route=None):
    """Digest of the masking selection a protected turn ran under (Standard masking; the digest format is unchanged)."""
    if rules is None:
        rules = {}
    if not isinstance(rules, dict) or any(
        not isinstance(path, tuple) or any(not isinstance(part, str) or not part for part in path)
        or not isinstance(kind, str) for path, kind in rules.items()
    ):
        raise ValueError("invalid_masking_input")
    from .masking_modes import CAPABILITY_SCHEMA, validate_exclusions
    if not isinstance(exclusions, dict) or set(exclusions) != {"category", "message", "context"} or type(exclusions["message"]) is not bool:
        raise ValueError("invalid_masking_input")
    # "contract": "modes" is kept as the stored marker so that turns written before the contract setting was removed still verify.
    value = {"contract": "modes", "category": category, "message_kind": message_kind,
             "rules": [[list(path), kind] for path, kind in sorted(rules.items())]}
    value.update(mode=mode, schema=CAPABILITY_SCHEMA, exclusions={
        "category": [list(path) for path in sorted(validate_exclusions(exclusions["category"]))],
        "message": exclusions["message"],
        "context": [list(path) for path in sorted(validate_exclusions(exclusions["context"]))]})
    if route is not None:
        # Only the subscription route adds this: its history is bound to the grant revision it ran under.
        value["route"] = route
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def input_selection(turn):
    value = turn.protected_input
    if not isinstance(value, dict):
        raise ValueError
    selection = value.get("selection")
    if "selection" in value and (not isinstance(selection, str) or len(selection) != 64):
        raise ValueError
    return selection


def encode_input(turn, text, release, selection=None):
    record = asdict(release)
    result = {"text": text, "release": record, "mac": _mac(turn, text, record, selection)}
    if selection is not None:
        result["selection"] = selection
    return result


def verified_input(turn):
    value = turn.protected_input
    if not isinstance(value, dict) or set(value) not in ({"text", "release", "mac"}, {"text", "release", "mac", "selection"}):
        raise ValueError
    selection = input_selection(turn)
    text, record, mac = value["text"], value["release"], value["mac"]
    if not isinstance(text, str) or not isinstance(record, dict) or not isinstance(mac, str):
        raise ValueError
    release = Release(**record)
    if not isinstance(turn.protected_replay, list) or record not in turn.protected_replay:
        raise ValueError
    if not hmac.compare_digest(_mac(turn, text, record, selection), mac):
        raise ValueError
    return text, release
