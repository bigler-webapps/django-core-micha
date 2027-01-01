"""Shipping and VAT by the same rules for every shop. Pure functions, no database.

Weights and sizes are in any unit, the same for articles and tariff steps (for example grams and millimetres).
"""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from math import prod

MISSING_WEIGHT = "missing_weight"
NO_MATCHING_STEP = "no_matching_step"
RAPPEN = Decimal("0.01")


@dataclass(frozen=True)
class Article:
    quantity: int
    weight: Decimal | int | None
    size: tuple | None = None  # three edges


@dataclass(frozen=True)
class Step:
    max_weight: Decimal | int
    price: Decimal | int | str
    max_size: tuple | None = None  # three edges; None: no size limit


@dataclass(frozen=True)
class Shipping:
    price: Decimal | None  # None: shipping is not possible
    reason: str | None = None

    @property
    def possible(self):
        return self.price is not None


def _number(value):
    return Decimal(str(value))


def _edges(size):
    edges = sorted(map(_number, size))
    if len(edges) != 3:
        raise ValueError("a size has three edges")
    return edges


def _matches(step, weight, sizes):
    """``sizes`` holds ``(quantity, sorted edges)`` of the articles that have a size."""
    if weight > _number(step.max_weight):
        return False
    if step.max_size is None:
        return True
    limit = _edges(step.max_size)
    # Sorted edges compared pairwise: the article fits in one of its orientations.
    return (all(edge <= most for _, edges in sizes for edge, most in zip(edges, limit))
            and sum(quantity * prod(edges) for quantity, edges in sizes) <= prod(limit))


def shipping_price(articles, steps, *, goods_total=None, free_from=None):
    """The price of the cheapest matching step, or why shipping is not possible.

    With ``free_from`` the price is zero from that ``goods_total`` on, where shipping is possible.
    """
    if free_from is not None and goods_total is None:
        raise ValueError("free_from needs goods_total")
    articles = [article for article in articles if article.quantity]
    if any(article.quantity < 0 for article in articles):
        raise ValueError("a quantity is not negative")
    if any(article.weight is None for article in articles):
        return Shipping(None, MISSING_WEIGHT)
    weight = sum((article.quantity * _number(article.weight) for article in articles), Decimal(0))
    sizes = [(article.quantity, _edges(article.size)) for article in articles if article.size is not None]
    prices = [_number(step.price) for step in steps if _matches(step, weight, sizes)]
    if not prices:
        return Shipping(None, NO_MATCHING_STEP)
    if free_from is not None and _number(goods_total) >= _number(free_from):
        return Shipping(Decimal("0.00"))
    return Shipping(min(prices))


def included_vat(total, rate):
    """The VAT contained in ``total`` for ``rate`` in percent (for example ``"8.1"``), rounded to Rappen."""
    total, rate = _number(total), _number(rate)
    if rate < 0:
        raise ValueError("a rate is not negative")
    return (total * rate / (100 + rate)).quantize(RAPPEN, rounding=ROUND_HALF_UP)
