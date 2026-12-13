from decimal import Decimal

import pytest

from django_core_micha.billing.metering_prices import UnpricedRoute, exact_source_amount, pin_tariff, worst_case_source_amount


def test_explicit_tariff_and_stable_version(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"model": {"input": "0.25", "output": "2"}}
    with pytest.raises(UnpricedRoute, match="^unpriced_route$"):
        pin_tariff("unknown")
    pinned = pin_tariff("model")
    assert pinned == pin_tariff("model")
    assert pinned["rates"]["cache_read"] == "0.25"
    settings.AI_MODEL_PRICES_USD_PER_MILLION["model"]["input"] = "0.26"
    assert pin_tariff("model")["tariff_version"] != pinned["tariff_version"]


def test_tier_pricing_and_bounds(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"model": {
        "input": "1", "output": "2", "cache_read": "0.1", "cache_write": "3",
        "tiers": [{"above_prompt_tokens": 100, "input": "4", "output": "5", "cache_write": "6"}],
    }}
    rates = pin_tariff("model")["rates"]
    assert exact_source_amount(rates, input_tokens=90, output_tokens=10, cache_read_tokens=10) == Decimal("0.000111")
    assert exact_source_amount(rates, input_tokens=91, output_tokens=10, cache_read_tokens=10) == Decimal("0.000415")
    assert worst_case_source_amount(rates, max_input_tokens=101, max_output_tokens=10) == Decimal("0.000656")
    for bad in (None, 0, -1, True):
        with pytest.raises(UnpricedRoute, match="^unbounded_cost$"):
            worst_case_source_amount(rates, max_input_tokens=100, max_output_tokens=bad)


def test_worst_case_bounds_a_cheaper_higher_tier(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"model": {
        "input": "4", "output": "5", "tiers": [{"above_prompt_tokens": 100, "input": "1", "output": "1"}],
    }}
    rates = pin_tariff("model")["rates"]
    assert worst_case_source_amount(rates, max_input_tokens=101, max_output_tokens=10) == Decimal("0.000454")


@pytest.mark.parametrize("row", [{"input": "1"}, {"input": "NaN", "output": "2"},
                                  {"input": "1", "output": "2", "currency": "GBP"}])
def test_invalid_tariff_fails_closed(settings, row):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"model": row}
    with pytest.raises(UnpricedRoute, match="^unpriced_route$"):
        pin_tariff("model")
