"""Cost of a model call from the central price card: USD micros (cap) and tokens (payment).

USD micros of a token route are ``tokens x usd_per_million`` exactly. Reservations round up, a settled
amount rounds half up (USD) or up (tokens). Cache read and write tokens are priced as input tokens,
because the price card carries no cache rates.
"""

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

MILLION = Decimal(1_000_000)


class PricingError(ValueError):
    """The route has no price or its cost cannot be bounded (``unpriced_route``)."""


def _count(value):
    if type(value) is not int or value < 0:
        raise PricingError("invalid_count")
    return value


def _seconds(value):
    try:
        seconds = Decimal(str(value))
    except Exception:
        raise PricingError("invalid_audio_seconds") from None
    if not seconds.is_finite() or seconds < 0:
        raise PricingError("invalid_audio_seconds")
    return seconds


def is_audio(entry):
    return "usd_per_audio_second" in entry


def _micros(value, rounding):
    return int(value.quantize(Decimal(1), rounding=rounding))


def worst_case(entry, *, max_input_tokens=None, max_output_tokens=None, max_audio_seconds=None):
    """Maximum ``(usd_micros, tokens)`` of a call; refuses a call whose cost is not bounded."""
    if entry is None:
        raise PricingError("unpriced_route")
    if is_audio(entry):
        if max_input_tokens is not None or max_output_tokens is not None or max_audio_seconds is None:
            raise PricingError("unbounded_cost")
        seconds = _seconds(max_audio_seconds)
        if seconds <= 0:
            raise PricingError("unbounded_cost")
        return cost(entry, audio_seconds=seconds, usd_rounding=ROUND_CEILING)
    if max_audio_seconds is not None or max_input_tokens is None or max_output_tokens is None:
        raise PricingError("unbounded_cost")
    return cost(entry, input_tokens=_count(max_input_tokens), output_tokens=_count(max_output_tokens),
                usd_rounding=ROUND_CEILING)


def cost(entry, *, input_tokens=0, output_tokens=0, cache_read_tokens=0, cache_write_tokens=0,
         audio_seconds=None, usd_rounding=ROUND_HALF_UP):
    """``(usd_micros, tokens)`` of measured or estimated usage at the given price entry."""
    if entry is None:
        raise PricingError("unpriced_route")
    if is_audio(entry):
        if audio_seconds is None:
            raise PricingError("audio_seconds_required")
        seconds = _seconds(audio_seconds)
        usd = seconds * Decimal(str(entry["usd_per_audio_second"])) * MILLION
        tokens = seconds * Decimal(str(entry["tokens_per_audio_second"]))
        return _micros(usd, usd_rounding), _micros(tokens, ROUND_CEILING)
    if audio_seconds is not None:
        raise PricingError("unit_mismatch")
    prompt = _count(input_tokens) + _count(cache_read_tokens) + _count(cache_write_tokens)
    output = _count(output_tokens)
    usd = prompt * Decimal(str(entry["usd_per_million_input"])) + output * Decimal(str(entry["usd_per_million_output"]))
    tokens = (prompt * Decimal(str(entry["tokens_per_million_input"]))
              + output * Decimal(str(entry["tokens_per_million_output"]))) / MILLION
    return _micros(usd, usd_rounding), _micros(tokens, ROUND_CEILING)
