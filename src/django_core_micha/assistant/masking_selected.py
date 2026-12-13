"""Mask only explicitly selected fields before disclosure."""
import secrets

from .masking import (OPERATIONS, PATTERNS, _CARD, _UUID, _detect_spans,
                      _luhn, _replace_spans, _safe_value)
from .masking_detector import MaskingDetector, MaskingError


def rules_overlap(a, b):
    return any(all(x == y or x == "*" or y == "*" for x, y in zip(left, right))
               for left in a for right in b)


def selected_present(value, rules):
    if not isinstance(rules, dict):
        raise MaskingError("invalid_masking_input")
    selected = {path: kind for path, kind in rules.items()
                if not isinstance(kind, str) or (kind not in OPERATIONS and kind != "static_text")}
    for path, kind in selected.items():
        if (not isinstance(path, tuple) or any(not isinstance(p, str) or not p for p in path)
                or not isinstance(kind, str)):
            raise MaskingError("invalid_masking_input")
    paths = list(selected)
    if any(len(a) < len(b) and rules_overlap({a: None}, {b: None}) for a in paths for b in paths):
        raise MaskingError("invalid_masking_input")
    present = False

    def visit(item, path=()):
        nonlocal present
        if item is None:
            return
        if path in selected:
            kind = selected[path]
            if ((kind == "free_text" and not isinstance(item, str)) or
                    (kind != "free_text" and not isinstance(item, (str, int, float, bool)))):
                raise MaskingError("invalid_masking_input")
            present = True
            return
        next_parts = {rule[len(path)] for rule in selected
                      if len(rule) > len(path) and rule[:len(path)] == path}
        if not next_parts:
            return
        if isinstance(item, dict):
            if "*" in next_parts:
                raise MaskingError("invalid_masking_input")
            for key, child in item.items():
                if key in next_parts:
                    visit(child, path + (key,))
        elif isinstance(item, list):
            if next_parts != {"*"}:
                raise MaskingError("invalid_masking_input")
            for child in item:
                visit(child, path + ("*",))
        else:
            raise MaskingError("invalid_masking_input")

    visit(value)
    return present


def _rules(rules, profile):
    if rules is None:
        return {}
    if not isinstance(rules, dict):
        raise MaskingError("invalid_masking_input")
    selected = {path: kind for path, kind in rules.items()
                if not isinstance(kind, str) or (kind not in OPERATIONS and kind != "static_text")}
    if not selected:
        return {}
    if (not isinstance(getattr(profile, "types", None), dict) or
            type(getattr(profile, "requires_detector", None)) is not bool):
        raise MaskingError("invalid_masking_input")
    for path, kind in selected.items():
        if (not isinstance(path, tuple) or
                any(not isinstance(part, str) or not part for part in path) or
                not isinstance(kind, str) or
                (kind != "free_text" and kind not in profile.types)):
            raise MaskingError("invalid_masking_input")
    paths = list(selected)
    if any(len(a) < len(b) and all(x == y or x == "*" or y == "*"
                                   for x, y in zip(a, b))
           for a in paths for b in paths):
        raise MaskingError("invalid_masking_input")
    return selected


async def mask_selected(value, profile, *, rules, detector=None, mode="standard", exclusions=(), strict=False):
    from .masking_modes import STANDARD, CONTEXT, validate_exclusions, is_excluded
    if mode not in (STANDARD, CONTEXT):
        raise MaskingError("invalid_masking_input")
    exclusions = validate_exclusions(exclusions)
    selected = _rules(rules, profile)
    if any(rules_overlap({path: None}, {rule: None}) for path in exclusions for rule in selected):
        raise MaskingError("invalid_masking_input")
    if not selected and mode == STANDARD:
        return value, {}
    if (not isinstance(getattr(profile, "types", None), dict) or
            type(getattr(profile, "requires_detector", None)) is not bool):
        raise MaskingError("invalid_masking_input")
    if not _safe_value(value):
        raise MaskingError("invalid_masking_input")
    selected_present(value, selected)
    items = []

    def collect(item, path=()):
        if item is None:
            return
        if path in selected:
            kind = selected[path]
            if kind == "free_text":
                if not isinstance(item, str):
                    raise MaskingError("invalid_masking_input")
                items.append((item, True))
            return
        next_parts = {rule[len(path)] for rule in selected
                      if len(rule) > len(path) and rule[:len(path)] == path}
        if mode == CONTEXT and isinstance(item, str) and not next_parts:
            if not is_excluded(path, exclusions):
                items.append((item, False))
            return
        if not next_parts and mode != CONTEXT:
            return
        if isinstance(item, dict):
            if "*" in next_parts:
                raise MaskingError("invalid_masking_input")
            for key, child in item.items():
                if mode == CONTEXT or key in next_parts:
                    collect(child, path + (key,))
        elif isinstance(item, list):
            if next_parts and next_parts != {"*"}:
                raise MaskingError("invalid_masking_input")
            for child in item:
                collect(child, path + ("*",))
        elif next_parts:
            raise MaskingError("invalid_masking_input")

    collect(value)
    # Under modes a mandatory free_text value is always detected (strict); only unselected UUID-shaped
    # text is skipped. Released contracts keep skipping every canonical UUID.
    def detect_item(item, mandatory):
        return bool(item) and ((strict and mandatory) or not _UUID.fullmatch(item))

    eligible = [item for item, mandatory in items if detect_item(item, mandatory)]
    per_item = []
    if eligible and not profile.requires_detector and (strict or mode == CONTEXT):
        raise MaskingError("invalid_masking_input")
    if eligible and profile.requires_detector:
        types = sorted(profile.types)
        if not types:
            raise MaskingError("invalid_masking_input")
        text = "\n".join(eligible)
        if (any(len(item) > 16384 or len(item.encode("utf-8")) > 65536 for item in eligible)
                or len(text) > 16384 or len(text.encode("utf-8")) > 65536):
            raise MaskingError()
        try:
            spans = await _detect_spans(detector or MaskingDetector(), text, types)
        except Exception:
            raise MaskingError() from None
        offset = 0
        for item in eligible:
            end = offset + len(item)
            per_item.append([(max(a, offset) - offset, min(b, end) - offset, kind)
                             for a, b, kind in spans if a < end and b > offset])
            offset = end + 1
    span_iter = iter(per_item)
    mapping = {}

    def replacement(original, kind):
        if kind == "person_name" and profile.types.get(kind) is True and isinstance(original, str) and original:
            token = "[NAME_" + secrets.token_hex(16) + "]"
            mapping[token] = original
            return token
        return "[MASKED]"

    def walk(item, path=()):
        if item is None:
            return None
        if path in selected and selected[path] != "free_text":
            return replacement(item, selected[path])
        if path in selected or (mode == CONTEXT and isinstance(item, str) and not is_excluded(path, exclusions)):
            spans = [(m.start(), m.end(), k) for k, pattern in PATTERNS
                     if k in profile.types for m in pattern.finditer(item)]
            if "card_number" in profile.types:
                spans.extend((m.start(), m.end(), "card_number") for m in _CARD.finditer(item) if _luhn(m.group()))
            if profile.requires_detector and detect_item(item, path in selected):
                spans.extend(next(span_iter))
            return _replace_spans(item, spans, replacement)
        if isinstance(item, dict):
            return {key: walk(child, path + (key,)) for key, child in item.items()}
        if isinstance(item, list):
            return [walk(child, path + ("*",)) for child in item]
        return item

    return walk(value), mapping
