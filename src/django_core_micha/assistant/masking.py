"""Shared masking helpers: deterministic patterns, span validation and the bounded detector call.

Masking is Standard only (see ``masking_selected``): a field is masked exactly when a trusted rule selects it.
"""
import re
import math
import asyncio
import random
import zlib
from time import monotonic

from .masking_detector import DetectorBusy, MaskingDetector, MaskingError  # ``masking.MaskingDetector`` stays importable
from .masking_reuse import KeptResults

# Marker kinds of the removed legacy contracts. They are no rule kinds any more: ``masking_selected`` ignores them.
OPERATIONS = {"booking_date", "value_date", "amount", "currency"}
# Detector call bounds; formerly the settings DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS / _TOTAL_TIMEOUT.
DETECTOR_CHUNK_CHARS = 1200
DETECTOR_TOTAL_TIMEOUT = 30
# Pause before asking a busy detector again: first and longest, in seconds. The total timeout above bounds the sum.
BUSY_WAIT_FIRST = 0.25
BUSY_WAIT_MAX = 2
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


def _part_end(text, start):
    """Where the part that begins at ``start`` ends.

    Among the whitespaces in the last third of the size limit, the one whose preceding text has the lowest checksum
    wins (the latest of equals). The choice follows the text rather than the distance from ``start``: after a change
    in one part, the cuts usually fall on the same places again and the kept results of the later parts still apply.
    Without whitespace there it is the last one before the limit, else the limit.
    """
    size = DETECTOR_CHUNK_CHARS
    end = start + size
    if end >= len(text):
        return len(text)
    # At least 101 characters, so that the overlap of 100 always makes progress. Latest first.
    cuts = [i + 1 for i in range(end - 1, start + 99, -1) if text[i].isspace()]
    late = [cut for cut in cuts if cut - start >= size * 2 // 3]
    if late:
        return min(late, key=lambda cut: zlib.crc32(text[max(0, cut - 48):cut].encode("utf-8", "surrogatepass")))
    return cuts[0] if cuts else end


async def _search_part(client, text, types, kept, deadline):
    """The spans of one part: a kept result, else the detector's answer, waiting while the detector is busy."""
    attempt = 0
    while True:
        # Looked up again after every wait: another request may have searched this text meanwhile.
        response = await kept.load(text) if kept else None
        if response is not None:
            try:
                return _validate_spans(response, text, types)
            except MaskingError:
                pass  # An unusable entry: search the text.
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise MaskingError()
        try:
            response = await asyncio.wait_for(client.detect(text, types), timeout=remaining)
        except DetectorBusy:
            # Growing and jittered, so that waiting requests do not all come back at the same moment.
            delay = min(BUSY_WAIT_MAX, BUSY_WAIT_FIRST * 2 ** attempt) * random.uniform(0.5, 1)
            if delay >= deadline - monotonic():
                raise
            await asyncio.sleep(delay)
            attempt += 1
            continue
        spans = _validate_spans(response, text, types)
        if kept:
            await kept.save(text, spans)
        return spans


async def _detect_spans(client, text, types):
    deadline = monotonic() + DETECTOR_TOTAL_TIMEOUT
    # Only answers of the configured detector are kept: another client's answers must not stand in for them.
    kept = KeptResults(types) if type(client) is MaskingDetector else None
    result = []
    seen = set()
    start = 0
    while start < len(text):
        end = _part_end(text, start)
        for a, b, kind in await _search_part(client, text[start:end], types, kept, deadline):
            span = (a + start, b + start, kind)
            if span not in seen:
                seen.add(span)
                result.append(span)
        if end == len(text):
            break
        start = end - 100
    return result
