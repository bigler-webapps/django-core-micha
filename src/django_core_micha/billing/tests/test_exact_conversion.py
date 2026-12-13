from decimal import Decimal

import pytest

from django_core_micha.billing.exact_conversion import convert_to_chf


def test_usd_base_conversion_uses_same_snapshot():
    rates = {"CHF": "0.90", "EUR": "0.75"}
    assert convert_to_chf("2", "EUR", rates) == Decimal("2.4")
    assert convert_to_chf("2", "USD", rates) == Decimal("1.8")
    assert convert_to_chf("2", "CHF", None) == Decimal("2")


@pytest.mark.parametrize("amount,currency,rates", [
    ("2", "EUR", {"CHF": "0.90"}),
    ("2", "EUR", {"CHF": "0.90", "EUR": "0"}),
    ("2", "USD", {"CHF": "NaN"}),
    (2.0, "CHF", None),
    ("-1", "CHF", None),
])
def test_conversion_rejects_invalid_inputs(amount, currency, rates):
    with pytest.raises(ValueError):
        convert_to_chf(amount, currency, rates)


def test_single_rounding_at_pico_boundary():
    assert convert_to_chf('0.0000000000005', 'CHF', None) == Decimal('0.000000000001')
    assert convert_to_chf('0.0000000000004', 'CHF', None) == Decimal('0')
    assert convert_to_chf('0.0149999999999', 'CHF', None) == Decimal('0.015000000000')
    assert convert_to_chf('1', 'EUR', {'CHF': '0.9', 'EUR': '0.7'}) == Decimal('1.285714285714')
