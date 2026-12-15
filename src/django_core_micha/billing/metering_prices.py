"""Pin explicit provider prices and calculate unrounded source amounts."""
import hashlib
import json
from decimal import Decimal, InvalidOperation, localcontext

from django_core_micha import ai_prices


class UnpricedRoute(ValueError):
    """A stable reason why a paid request cannot be bounded."""


def _rate(value):
    if isinstance(value, bool) or value is None:
        raise ValueError
    number = Decimal(str(value))
    if not number.is_finite() or number < 0:
        raise ValueError
    return str(number)


def pin_tariff(model):
    table = ai_prices.get_price_table()
    row = table.get(model) if isinstance(table, dict) else None
    try:
        if (not isinstance(row, dict) or "unit" in row or "price_per_audio_second" in row
                or "input" not in row or "output" not in row):
            raise ValueError
        currency = row.get("currency", "USD")
        if currency not in ("USD", "EUR", "CHF"):
            raise ValueError
        rates = {key: _rate(row[key]) for key in ("input", "output")}
        for key in ("cache_read", "cache_write"):
            rates[key] = _rate(row.get(key, row["input"]))
        tiers = row.get("tiers", [])
        if not isinstance(tiers, list):
            raise ValueError
        rates["tiers"] = []
        for tier in tiers:
            if not isinstance(tier, dict) or type(tier.get("above_prompt_tokens")) is not int or tier["above_prompt_tokens"] < 0:
                raise ValueError
            entry = {"above_prompt_tokens": tier["above_prompt_tokens"]}
            entry.update({key: _rate(tier[key]) for key in ("input", "output", "cache_read", "cache_write") if key in tier})
            rates["tiers"].append(entry)
        version = row.get("version")
        if version is None:
            canonical = json.dumps(row, sort_keys=True, separators=(",", ":"), default=str)
            version = hashlib.sha256(canonical.encode()).hexdigest()[:16]
        if not isinstance(version, str) or not version or len(version) > 80:
            raise ValueError
        return {"tariff_version": version, "source_currency": currency, "rates": rates}
    except (ValueError, TypeError, InvalidOperation, KeyError) as exc:
        raise UnpricedRoute("unpriced_route") from exc


def pin_duration_tariff(model):
    table = ai_prices.get_price_table()
    row = table.get(model) if isinstance(table, dict) else None
    try:
        if (not isinstance(row, dict) or row.get("unit") != "audio_second"
                or any(key in row for key in ("input", "output", "cache_read", "cache_write", "tiers"))):
            raise ValueError
        currency = row.get("currency", "USD")
        if currency not in ("USD", "EUR", "CHF"):
            raise ValueError
        rates = {"unit": "audio_second", "audio_second": _rate(row.get("price_per_audio_second"))}
        version = row.get("version")
        if version is None:
            canonical = json.dumps(row, sort_keys=True, separators=(",", ":"), default=str)
            version = hashlib.sha256(canonical.encode()).hexdigest()[:16]
        if not isinstance(version, str) or not version or len(version) > 80:
            raise ValueError
        return {"tariff_version": version, "source_currency": currency, "rates": rates}
    except (ValueError, TypeError, InvalidOperation, KeyError) as exc:
        raise UnpricedRoute("unpriced_route") from exc


def normalize_audio_seconds(value):
    try:
        if isinstance(value, bool) or not isinstance(value, (int, Decimal, str)):
            raise ValueError
        number = Decimal(value)
        if not number.is_finite() or number < 0:
            raise ValueError
        if not number:
            return "0"
        parts = number.as_tuple()
        end = len(parts.digits)
        while parts.digits[end - 1] == 0:
            end -= 1
        exponent = parts.exponent + len(parts.digits) - end
        number = Decimal((parts.sign, parts.digits[:end], exponent))
        if number.adjusted() > 12 or end > 30 or exponent < -9:
            raise ValueError
        result = format(number, "f")
        return result.rstrip("0").rstrip(".") if "." in result else result
    except (ValueError, TypeError, InvalidOperation) as exc:
        raise ValueError("invalid_usage") from exc


def exact_duration_amount(pinned_rates, *, audio_seconds):
    seconds = normalize_audio_seconds(audio_seconds)
    rate = pinned_rates["audio_second"]
    with localcontext() as context:
        context.prec = max(80, len(str(rate)) + len(seconds) + 20)
        return Decimal(rate) * Decimal(seconds)


def worst_case_duration_amount(pinned_rates, *, max_audio_seconds):
    try:
        seconds = normalize_audio_seconds(max_audio_seconds)
        if Decimal(seconds) <= 0:
            raise ValueError
    except ValueError as exc:
        raise UnpricedRoute("unbounded_cost") from exc
    return exact_duration_amount(pinned_rates, audio_seconds=seconds)


def _applicable(rates, prompt):
    current = {key: rates[key] for key in ("input", "output", "cache_read", "cache_write")}
    for tier in sorted(rates.get("tiers", []), key=lambda item: item["above_prompt_tokens"]):
        if prompt > tier["above_prompt_tokens"]:
            current.update({key: value for key, value in tier.items() if key != "above_prompt_tokens"})
    return current


def _amount(rates, counts):
    # Decimal's default precision could silently round large token counts.
    precision = max(80, sum(len(str(v)) for v in rates.values()) + sum(len(str(v)) for v in counts) + 20)
    with localcontext() as context:
        context.prec = precision
        return sum((Decimal(str(rate)) * count for rate, count in zip(rates.values(), counts)), Decimal(0)) / Decimal(1000000)


def exact_source_amount(pinned_rates, *, input_tokens, output_tokens, cache_read_tokens=0, cache_write_tokens=0):
    counts = (input_tokens, output_tokens, cache_read_tokens, cache_write_tokens)
    if any(type(count) is not int or count < 0 for count in counts):
        raise ValueError("invalid_usage")
    rates = _applicable(pinned_rates, input_tokens + cache_read_tokens + cache_write_tokens)
    return _amount(rates, counts)


def worst_case_source_amount(pinned_rates, *, max_input_tokens, max_output_tokens):
    if any(type(bound) is not int or bound <= 0 for bound in (max_input_tokens, max_output_tokens)):
        raise UnpricedRoute("unbounded_cost")
    # A lower tier may be more expensive than a later tier; bound every possible tier.
    prompts = [0] + [tier["above_prompt_tokens"] + 1 for tier in pinned_rates.get("tiers", []) if tier["above_prompt_tokens"] < max_input_tokens]
    candidates = [_applicable(pinned_rates, prompt) for prompt in prompts]
    input_rate = max(Decimal(row[key]) for row in candidates for key in ("input", "cache_read", "cache_write"))
    output_rate = max(Decimal(row["output"]) for row in candidates)
    return _amount({"input": input_rate, "output": output_rate}, (max_input_tokens, max_output_tokens))
