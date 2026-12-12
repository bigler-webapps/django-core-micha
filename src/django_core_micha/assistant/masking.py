"""Mask typed JSON values and lexical spans before disclosure."""
import re
import math
import secrets
import asyncio
from time import monotonic

from django.conf import settings

from .masking_detector import MaskingDetector, MaskingError

ALIASES = {
    "birthday": "birth_date", "birthdaydate": "birth_date", "dateofbirth": "birth_date",
    "geburtstag": "birth_date", "geburtsdatum": "birth_date", "birthdate": "birth_date",
    "iban": "iban", "bankiban": "iban", "bankaccountnumber": "bank_account_number",
    "cardnumber": "card_number", "firstname": "person_name", "lastname": "person_name",
    "displayname": "person_name", "fullname": "person_name", "address": "address",
    "zipcode": "address", "city": "address", "phone": "phone", "email": "email",
    "recipientemail": "email",
}
OPERATIONS = {"booking_date", "value_date", "amount", "currency"}
PATTERNS = [
    ("iban", re.compile(r"(?i)\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30}\b")),
    ("birth_date", re.compile(r"(?i)\b(?:date of birth|birthday|geburtsdatum|geburtstag)\s*[:=]\s*\d{1,4}[./-]\d{1,2}[./-]\d{1,4}\b")),
    ("bank_account_number", re.compile(r"(?i)\b(?:bank account number|account number)\s*[:=]\s*[0-9][0-9 -]{4,30}[0-9]\b")),
    ("card_number", re.compile(r"(?i)\b(?:card number)\s*[:=]\s*[0-9][0-9 -]{10,25}[0-9]\b")),
]


_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z")

_CARD = re.compile(r"(?<![0-9])(?:[0-9][ -]?){12,18}[0-9](?![0-9])")


def _luhn(value):
    digits = [int(c) for c in value if c.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for index, digit in enumerate(reversed(digits)):
        if index % 2:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _safe_value(value):
    if value is None or type(value) in (str, bool, int):
        return True
    if type(value) is float:
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_safe_value(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _safe_value(item) for key, item in value.items())
    return False


def _normal(key):
    return re.sub(r"[^a-z0-9]", "", key.lower())


def _validate_spans(response, text, types):
    if not isinstance(response, dict) or set(response) != {"schema", "spans"} or type(response["schema"]) is not int or response["schema"] != 1 or not isinstance(response["spans"], list) or len(response["spans"]) > 1024:
        raise MaskingError()
    result = []
    for span in response["spans"]:
        if (not isinstance(span, dict) or set(span) != {"start", "end", "type"} or
            type(span["start"]) is not int or type(span["end"]) is not int or
            not 0 <= span["start"] < span["end"] <= len(text) or span["type"] not in types):
            raise MaskingError()
        result.append((span["start"], span["end"], span["type"]))
    return result


async def mask_value(value, profile, *, fields=None, detector=None):
    if not isinstance(getattr(profile, "types", None), dict) or type(getattr(profile, "requires_detector", None)) is not bool:
        raise MaskingError("invalid_masking_input")
    fields = {} if fields is None else fields
    if not isinstance(fields, dict) or any(not isinstance(k, tuple) or any(not isinstance(x, str) for x in k) or not isinstance(v, str) for k, v in fields.items()):
        raise MaskingError("invalid_masking_input")
    if not _safe_value(value) or any(v not in OPERATIONS and v != "static_text" and v not in ALIASES.values() for v in fields.values()):
        raise MaskingError("invalid_masking_input")
    mapping = {}
    client = detector or MaskingDetector()

    def replacement(original, kind):
        if kind == "person_name" and profile.types.get(kind) is True and isinstance(original, str) and original:
            token = "[NAME_" + secrets.token_hex(16) + "]"
            mapping[token] = original
            return token
        return "[MASKED]"

    detector_items = []

    def collect(item, path=(), kind=None):
        kind = fields.get(path, kind)
        if kind == "static_text":
            if not isinstance(item, str):
                raise MaskingError("invalid_masking_input")
            return
        if kind in OPERATIONS:
            if not _safe_value(item) or isinstance(item, (dict, list)):
                raise MaskingError("invalid_masking_input")
            return
        if kind in profile.types:
            return
        if isinstance(item, dict):
            for key, child in item.items():
                child_path = path + (key,)
                trusted = _normal(key) in ALIASES or any(p[:len(child_path)] == child_path for p in fields)
                if not trusted:
                    collect(key)
                collect(child, child_path, ALIASES.get(_normal(key)))
        elif isinstance(item, list):
            for child in item:
                collect(child, path + ("*",))
        elif isinstance(item, str) and item and not _UUID.fullmatch(item):
            detector_items.append(item)

    detector_spans = []
    if profile.requires_detector:
        collect(value)
        if detector_items:
            types = sorted(profile.types)
            if not types:
                raise MaskingError("invalid_masking_input")
            text = "\n".join(detector_items)
            if (any(len(item) > 16384 or len(item.encode("utf-8")) > 65536 for item in detector_items)
                    or len(text) > 16384 or len(text.encode("utf-8")) > 65536):
                raise MaskingError()
            try:
                spans = await _detect_spans(client, text, types)
            except Exception:
                raise MaskingError() from None
            offset = 0
            for item in detector_items:
                end = offset + len(item)
                detector_spans.append([(max(a, offset) - offset, min(b, end) - offset, typ)
                                       for a, b, typ in spans if a < end and b > offset])
                offset = end + 1
    span_iter = iter(detector_spans)

    async def walk(item, path=(), kind=None):
        kind = fields.get(path, kind)
        if kind == "static_text":
            if not isinstance(item, str):
                raise MaskingError("invalid_masking_input")
            return item
        if kind in OPERATIONS:
            if not _safe_value(item) or isinstance(item, (dict, list)):
                raise MaskingError("invalid_masking_input")
            return item
        if kind in profile.types:
            return replacement(item, kind)
        if isinstance(item, dict):
            if any(not isinstance(k, str) for k in item):
                raise MaskingError("invalid_masking_input")
            result = {}
            for k, v in item.items():
                child_path = path + (k,)
                trusted = _normal(k) in ALIASES or any(p[:len(child_path)] == child_path for p in fields)
                masked_key = k if trusted else await walk(k)
                # Keys never receive restorable name placeholders.
                for token in tuple(mapping):
                    if token in masked_key:
                        masked_key = masked_key.replace(token, "[MASKED]")
                        del mapping[token]
                if masked_key in result:
                    raise MaskingError("invalid_masking_input")
                result[masked_key] = await walk(v, child_path, ALIASES.get(_normal(k)))
            return result
        if isinstance(item, list):
            return [await walk(v, path + ("*",)) for v in item]
        if item is None or type(item) in (bool, int, float):
            if not _safe_value(item):
                raise MaskingError("invalid_masking_input")
            return item
        if not isinstance(item, str):
            raise MaskingError("invalid_masking_input")
        spans = [(m.start(), m.end(), k) for k, pattern in PATTERNS if k in profile.types for m in pattern.finditer(item)]
        if "card_number" in profile.types:
            spans.extend((m.start(), m.end(), "card_number") for m in _CARD.finditer(item) if _luhn(m.group()))
        if profile.requires_detector and item and not _UUID.fullmatch(item):
            spans.extend(next(span_iter))
        return _replace_spans(item, spans, replacement)
    try:
        return await walk(value), mapping
    except MaskingError:
        raise
    except Exception:
        raise MaskingError("invalid_masking_input") from None


def _replace_spans(item, spans, replacement):
    merged = []
    for start, end, typ in sorted(spans):
        if merged and start < merged[-1][1]:
            a, b, kinds, count = merged[-1]
            merged[-1] = (a, max(b, end), kinds | {typ}, count + 1)
        else:
            merged.append((start, end, {typ}, 1))
    chunks, pos = [], 0
    for start, end, kinds, count in merged:
        chunks.append(item[pos:start])
        kind = "person_name" if kinds == {"person_name"} and count == 1 else None
        chunks.append(replacement(item[start:end], kind))
        pos = end
    chunks.append(item[pos:])
    return "".join(chunks)


async def _detect_spans(client, text, types):
    size = getattr(settings, "DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS", 1200)
    budget = getattr(settings, "DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT", 30)
    if (type(size) is not int or not 200 <= size <= 4000 or
            type(budget) not in (int, float) or not math.isfinite(budget) or not 1 <= budget <= 120):
        raise MaskingError()
    if len(text) <= size:
        return _validate_spans(await client.detect(text, types), text, types)

    deadline = monotonic() + budget
    result = []
    seen = set()
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            # Keep exactly 100 characters of overlap while guaranteeing progress.
            cut = next((i + 1 for i in range(end - 1, start + 99, -1) if text[i].isspace()), None)
            if cut is not None:
                end = cut
        chunk = text[start:end]
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise MaskingError()
        response = await asyncio.wait_for(client.detect(chunk, types), timeout=remaining)
        for a, b, kind in _validate_spans(response, chunk, types):
            span = (a + start, b + start, kind)
            if span not in seen:
                seen.add(span)
                result.append(span)
        if end == len(text):
            break
        start = end - 100
    return result
