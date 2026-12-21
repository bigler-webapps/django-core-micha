from decimal import Decimal

import pytest

from django_core_micha.billing.metering_prices import UnpricedRoute, exact_source_amount, pin_tariff, worst_case_source_amount


@pytest.mark.django_db  # the price lookup reads the stored app-config state first; none stored falls back to the table
def test_explicit_tariff_and_stable_version(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"model": {"input": "0.25", "output": "2"}}
    with pytest.raises(UnpricedRoute, match="^unpriced_route$"):
        pin_tariff("unknown")
    pinned = pin_tariff("model")
    assert pinned == pin_tariff("model")
    assert pinned["rates"]["cache_read"] == "0.25"
    settings.AI_MODEL_PRICES_USD_PER_MILLION["model"]["input"] = "0.26"
    assert pin_tariff("model")["tariff_version"] != pinned["tariff_version"]


@pytest.mark.django_db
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


@pytest.mark.django_db
def test_worst_case_bounds_a_cheaper_higher_tier(settings):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"model": {
        "input": "4", "output": "5", "tiers": [{"above_prompt_tokens": 100, "input": "1", "output": "1"}],
    }}
    rates = pin_tariff("model")["rates"]
    assert worst_case_source_amount(rates, max_input_tokens=101, max_output_tokens=10) == Decimal("0.000454")


@pytest.mark.django_db
@pytest.mark.parametrize("row", [{"input": "1"}, {"input": "NaN", "output": "2"},
                                  {"input": "1", "output": "2", "currency": "GBP"}])
def test_invalid_tariff_fails_closed(settings, row):
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"model": row}
    with pytest.raises(UnpricedRoute, match="^unpriced_route$"):
        pin_tariff("model")


def test_duration_tariff_amounts_and_canonical_seconds(settings):
    from django_core_micha.ai_prices import price_audio_usage, price_usage
    from django_core_micha.billing.metering_prices import (exact_duration_amount,
        normalize_audio_seconds, pin_duration_tariff, worst_case_duration_amount)

    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"speech": {
        "unit": "audio_second", "price_per_audio_second": "0.00012345678901234567890123456789"}}
    tariff = pin_duration_tariff("speech")
    assert tariff == pin_duration_tariff("speech")
    assert tariff["source_currency"] == "USD"
    rates = tariff["rates"]
    assert rates["unit"] == "audio_second"
    assert exact_duration_amount(rates, audio_seconds="2.5") == Decimal("0.000308641972530864197253086419725")
    assert worst_case_duration_amount(rates, max_audio_seconds=2) == Decimal("0.00024691357802469135780246913578")
    assert exact_duration_amount(rates, audio_seconds=0) == 0
    assert price_audio_usage("speech", "2.5") == 309
    assert {normalize_audio_seconds(value) for value in ("2.500", Decimal("2.50"), "25e-1")} == {"2.5"}
    assert {normalize_audio_seconds(value) for value in (0, "-0.00", Decimal("0E-9"))} == {"0"}
    with pytest.raises(UnpricedRoute, match="^unpriced_route$"):
        pin_tariff("speech")
    with pytest.raises(ValueError, match="^unit_mismatch$"):
        price_usage("speech", input_tokens=1, output_tokens=1)
    settings.AI_MODEL_PRICES_USD_PER_MILLION["speech"]["price_per_audio_second"] = "0"
    assert pin_duration_tariff("speech")["tariff_version"] != tariff["tariff_version"]
    assert price_audio_usage("speech", 100) == 0


@pytest.mark.parametrize("bad", [None, True, False, 1.5, "NaN", Decimal("Infinity"), "-1", "", object()])
def test_invalid_duration_seconds(bad):
    from django_core_micha.billing.metering_prices import exact_duration_amount, worst_case_duration_amount
    rates = {"unit": "audio_second", "audio_second": "0.01"}
    with pytest.raises(ValueError, match="^invalid_usage$"):
        exact_duration_amount(rates, audio_seconds=bad)
    with pytest.raises(UnpricedRoute, match="^unbounded_cost$"):
        worst_case_duration_amount(rates, max_audio_seconds=bad)


def test_duration_zero_bound_is_unbounded():
    from django_core_micha.billing.metering_prices import worst_case_duration_amount
    with pytest.raises(UnpricedRoute, match="^unbounded_cost$"):
        worst_case_duration_amount({"unit": "audio_second", "audio_second": "0"}, max_audio_seconds="0")


@pytest.mark.parametrize("overrides", [
    {"price_per_audio_second": None}, {"price_per_audio_second": True},
    {"price_per_audio_second": "NaN"}, {"price_per_audio_second": "Infinity"},
    {"price_per_audio_second": "-0.01"}, {"currency": "GBP"}, {"version": ""}, {"version": 1},
    *({key: 0} for key in ("input", "output", "cache_read", "cache_write", "tiers")),
    {"unit": "unknown"}, {"unit": "token"},
])
def test_duration_row_validation(settings, overrides):
    from django_core_micha.ai_prices import price_audio_usage
    from django_core_micha.billing.metering_prices import pin_duration_tariff
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"speech": {
        "unit": "audio_second", "price_per_audio_second": "0.001", **overrides}}
    for pin in (pin_tariff, pin_duration_tariff):
        with pytest.raises(UnpricedRoute, match="^unpriced_route$"):
            pin("speech")
    assert price_audio_usage("speech", "1") is None


@pytest.mark.parametrize("row", [None, {}, {"unit": "audio_second"},
    {"input": "1", "output": "2"}, {"input": "1", "output": "2", "price_per_audio_second": "0.1"}])
def test_duration_refuses_missing_and_token_rows(settings, row):
    from django_core_micha.ai_prices import price_audio_usage
    from django_core_micha.billing.metering_prices import pin_duration_tariff
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {} if row is None else {"speech": row}
    with pytest.raises(UnpricedRoute, match="^unpriced_route$"):
        pin_duration_tariff("speech")
    assert price_audio_usage("speech", 1) is None
    if row and "price_per_audio_second" in row:
        with pytest.raises(UnpricedRoute, match="^unpriced_route$"):
            pin_tariff("speech")


@pytest.mark.parametrize("currency", ["USD", "EUR", "CHF"])
def test_duration_currencies_and_explicit_version(settings, currency):
    from django_core_micha.ai_prices import price_audio_usage
    from django_core_micha.billing.metering_prices import pin_duration_tariff
    settings.AI_MODEL_PRICES_USD_PER_MILLION = {"speech": {
        "unit": "audio_second", "price_per_audio_second": "0.001", "currency": currency, "version": "v1"}}
    assert pin_duration_tariff("speech") == {"tariff_version": "v1", "source_currency": currency,
        "rates": {"unit": "audio_second", "audio_second": "0.001"}}
    assert price_audio_usage("speech", "1.25") == (1250 if currency == "USD" else None)


@pytest.mark.parametrize("bad", ["1e1000000000", "1e-1000000000", Decimal("1E+500"),
    "1234567890123456789012345678901", 1234567890123456789012345678901,
    10000000000000, "0.0000000001", "1.0000000001"])
def test_duration_seconds_rejects_excessive_decimal_bounds(bad):
    from django_core_micha.billing.metering_prices import normalize_audio_seconds

    with pytest.raises(ValueError, match="^invalid_usage$"):
        normalize_audio_seconds(bad)


@pytest.mark.parametrize("value,expected", [
    (9999999999999, "9999999999999"),
    (Decimal("9999999999999.999999999"), "9999999999999.999999999"),
    ("0.000000001", "0.000000001"), ("0.5", "0.5"), ("3600", "3600"),
    ("1.250", "1.25"), (0, "0"), (Decimal("0E-1000000000"), "0"),
    ("1.0000000000", "1"), ("0.0000000010", "0.000000001"), ("1E+2", "100"),
    ("9999999999999.9999999990000000000", "9999999999999.999999999"),
])
def test_duration_seconds_accepts_decimal_boundaries(value, expected):
    from django_core_micha.billing.metering_prices import normalize_audio_seconds

    assert normalize_audio_seconds(value) == expected
