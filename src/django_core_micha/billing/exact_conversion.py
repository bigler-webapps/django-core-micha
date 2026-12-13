"""Decimal-only currency conversion primitives for exact AI metering.

Callers must validate snapshot provenance and age before using these helpers.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext


CHF_QUANTUM = Decimal("0.000000000001")


def _decimal_string(value):
    if not isinstance(value, str):
        raise ValueError("decimal_string_required")
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("invalid_decimal") from exc
    if not result.is_finite():
        raise ValueError("invalid_decimal")
    return result


def convert_to_chf(amount, currency, rates):
    """Convert a decimal-string amount using a single USD-base rate set.

    Round once per operation to one trillionth of a franc. Snapshot selection,
    freshness, and identity are deliberately the caller's responsibility.
    """
    value = _decimal_string(amount)
    if value < 0:
        raise ValueError("negative_cost")
    if currency == "CHF":
        numerator = denominator = Decimal(1)
    else:
        if not isinstance(rates, dict):
            raise ValueError("missing_rate")
        try:
            numerator = _decimal_string(rates["CHF"])
            denominator = Decimal(1) if currency == "USD" else _decimal_string(rates[currency])
        except KeyError as exc:
            raise ValueError("missing_rate") from exc
        if numerator <= 0 or denominator <= 0:
            raise ValueError("invalid_rate")
    with localcontext() as context:
        context.prec = max(80, len(value.as_tuple().digits) + len(numerator.as_tuple().digits) + len(denominator.as_tuple().digits) + 30)
        return (value * numerator / denominator).quantize(CHF_QUANTUM, rounding=ROUND_HALF_UP)
