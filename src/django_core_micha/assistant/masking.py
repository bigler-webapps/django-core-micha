"""Shared masking helpers: deterministic patterns, span validation and the bounded detector call.

Masking is Standard only (see ``masking_selected``): a field is masked exactly when a trusted rule selects it.
"""
import re
import math
import asyncio
from time import monotonic

from .masking_detector import MaskingDetector, MaskingError  # noqa: F401  (``masking.MaskingDetector`` stays importable)

# Marker kinds of the removed legacy contracts. They are no rule kinds any more: ``masking_selected`` ignores them.
OPERATIONS = {"booking_date", "value_date", "amount", "currency"}
# Detector call bounds; formerly the settings DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS / _TOTAL_TIMEOUT.
DETECTOR_CHUNK_CHARS = 1200
DETECTOR_TOTAL_TIMEOUT = 30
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
    size, budget = DETECTOR_CHUNK_CHARS, DETECTOR_TOTAL_TIMEOUT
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
