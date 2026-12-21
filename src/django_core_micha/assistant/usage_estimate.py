"""The charge of a provider request whose usage the provider never reported.

A request that reached the provider is always settled. When no usage came back (interrupted stream, error after
the request left, no usage frame) the guard is told an estimate: the input tokens of the prompt estimate and
as many output tokens as make the charge equal ``DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS``, never more than
the output maximum that was reserved.
"""
import math
from decimal import Decimal

from django.conf import settings

DEFAULT_UNKNOWN_TURN_COST_USD_MICROS = 50_000


def unknown_turn_cost():
    value = getattr(settings, "DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS", DEFAULT_UNKNOWN_TURN_COST_USD_MICROS)
    return value if type(value) is int and value >= 0 else DEFAULT_UNKNOWN_TURN_COST_USD_MICROS


def estimated_usage(model, *, input_tokens, max_output_tokens):
    """The four usage keys of an estimated request (reads the price card: call it off the event loop)."""
    from django_core_micha.ai_policy import ai_guard

    card = ai_guard.price_card(model)
    rate = Decimal(str((card or {}).get("usd_per_million_output", 0)))
    if rate > 0:
        output_tokens = math.ceil(Decimal(unknown_turn_cost()) / rate)
    else:
        output_tokens = max_output_tokens  # no usable rate: the largest charge the reservation allowed
    return {"input_tokens": max(0, int(input_tokens)),
            "output_tokens": max(0, min(int(output_tokens), int(max_output_tokens))),
            "cache_read_tokens": 0, "cache_write_tokens": 0}
