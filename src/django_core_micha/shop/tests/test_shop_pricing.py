"""Shipping and included VAT."""
from decimal import Decimal

import pytest

from django_core_micha.shop.pricing import Article, Step, included_vat, shipping_price

SMALL = Step(max_weight=1000, price="7.00", max_size=(300, 200, 50))
LARGE = Step(max_weight=5000, price="10.50", max_size=(600, 400, 300))
UNSIZED = Step(max_weight=20000, price="25.00")


def price(articles, steps=(LARGE, SMALL), **options):
    return shipping_price(articles, steps, **options).price


def test_the_cheapest_matching_step_counts_up_to_its_limits():
    assert price([Article(2, 500, (300, 200, 25))]) == Decimal("7.00")  # weight, edges and volume at the limit
    assert price([Article(1, 1001, (10, 10, 10))]) == Decimal("10.50")
    assert price([Article(3, 100, (300, 200, 25))]) == Decimal("10.50")  # the summed volume
    assert price([Article(1, 100, (301, 10, 10))]) == Decimal("10.50")


def test_an_article_fits_in_any_orientation():
    assert price([Article(1, 100, (50, 300, 200))]) == Decimal("7.00")


def test_a_missing_size_is_no_limit():
    assert price([Article(1, 900, None)]) == Decimal("7.00")
    assert price([Article(1, 100, (9000, 9000, 9000))], [SMALL, UNSIZED]) == Decimal("25.00")


@pytest.mark.parametrize("article,reason", [
    (Article(1, None, (1, 1, 1)), "missing_weight"), (Article(1, 5001, None), "no_matching_step"),
    (Article(1, 1, (700, 1, 1)), "no_matching_step"),
])
def test_shipping_that_is_not_possible_says_why(article, reason):
    result = shipping_price([article], [SMALL, LARGE], goods_total="500", free_from="100")
    assert (result.possible, result.price, result.reason) == (False, None, reason)


def test_the_free_threshold_is_optional_and_inclusive():
    articles = [Article(1, 100)]
    assert price(articles, goods_total="99.95", free_from="100") == Decimal("7.00")
    assert price(articles, goods_total="100.00", free_from="100") == Decimal("0.00")
    with pytest.raises(ValueError):
        price(articles, free_from="100")


@pytest.mark.parametrize("total,rate,vat", [
    ("108.10", "8.1", "8.10"), ("10.00", "8.1", "0.75"), ("102.60", "2.6", "2.60"),
    ("0.41", "2.5", "0.01"), ("50.00", "0", "0.00"), (Decimal("1.05"), "100", "0.53"),
])
def test_the_included_vat_is_rounded_to_rappen(total, rate, vat):
    assert included_vat(total, rate) == Decimal(vat)
