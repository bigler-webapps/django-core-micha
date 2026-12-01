"""Authenticated provider representations for protected chat input."""
import hashlib
import hmac
import json
from dataclasses import asdict

from django.conf import settings

from .disclosure import Release


def _mac(turn, text, release):
    key = hmac.new(settings.SECRET_KEY.encode(), b"dcm-assistant-protected-input-v1", hashlib.sha256).digest()
    payload = [str(turn.chat_id), str(turn.pk), turn.sequence, text, release]
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def encode_input(turn, text, release):
    record = asdict(release)
    return {"text": text, "release": record, "mac": _mac(turn, text, record)}


def verified_input(turn):
    value = turn.protected_input
    if not isinstance(value, dict) or set(value) != {"text", "release", "mac"}:
        raise ValueError
    text, record, mac = value["text"], value["release"], value["mac"]
    if not isinstance(text, str) or not isinstance(record, dict) or not isinstance(mac, str):
        raise ValueError
    release = Release(**record)
    if not isinstance(turn.protected_replay, list) or record not in turn.protected_replay:
        raise ValueError
    if not hmac.compare_digest(_mac(turn, text, record), mac):
        raise ValueError
    return text, release
