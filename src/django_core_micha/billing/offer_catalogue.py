"""Validate and load explicitly published billing offers."""
import re

from .config import Plan

_MAX_INT = 2147483647
_COMMON = {"key", "kind", "name", "tax_code", "prices", "available"}
_FIELDS = {
    "subscription": _COMMON | {"token_allowance", "monthly_allowance"},
    "team_subscription": _COMMON | {"seats", "monthly_allowance"},
    "object_subscription": _COMMON | {"member_limit"},
    "team_package": _COMMON | {"term_months", "seats", "token_allowance"},
    "token_package": _COMMON | {"tokens"},
}
_REQUIRED = {
    "subscription": _COMMON - {"available"},
    "team_subscription": (_COMMON - {"available"}) | {"seats", "monthly_allowance"},
    "object_subscription": (_COMMON - {"available"}) | {"member_limit"},
    "team_package": (_COMMON - {"available"}) | {"term_months", "seats"},
    "token_package": (_COMMON - {"available"}) | {"tokens"},
}


def _positive(value, field):
    if type(value) is not int or not 1 <= value <= _MAX_INT:
        raise ValueError(f"{field} must be a positive integer at most {_MAX_INT}")


def validate_offer_snapshot(content, scope, revision):
    """Return plans for a snapshot; reject unknown or ambiguous fields."""
    if scope not in ("offers", "packages") or not isinstance(content, dict) or set(content) != {"offers"} or not isinstance(content["offers"], list):
        raise ValueError("catalogue must contain only an offers list")
    plans, keys = [], set()
    for item in content["offers"]:
        if not isinstance(item, dict) or item.get("kind") not in _FIELDS:
            raise ValueError("offer has invalid kind or shape")
        kind = item["kind"]
        if (scope == "offers") != (kind in ("subscription", "object_subscription", "team_subscription")):
            raise ValueError("offer kind does not match catalogue scope")
        if set(item) - _FIELDS[kind] or not _REQUIRED[kind] <= set(item):
            raise ValueError(f"{kind} offer has unknown or missing fields")
        key = item["key"]
        if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9_]{1,40}", key) or key in keys:
            raise ValueError("offer keys must be unique [a-z0-9_]{1,40}")
        keys.add(key)
        for field in ("name", "tax_code"):
            if not isinstance(item[field], str) or not item[field].strip():
                raise ValueError(f"{field} is required")
        if "available" in item and type(item["available"]) is not bool:
            raise ValueError("available must be a boolean")
        for field in ("token_allowance", "monthly_allowance", "term_months", "seats", "tokens", "member_limit"):
            if field in item:
                _positive(item[field], field)
        terms = item["prices"]
        valid_terms = {"month", "year"} if kind in ("subscription", "object_subscription", "team_subscription") else {"once"}
        if not isinstance(terms, dict) or not terms or set(terms) - valid_terms:
            raise ValueError("prices must contain supported terms")
        if kind == "subscription" and "year" in terms and "monthly_allowance" not in item:
            raise ValueError("annual offers require monthly_allowance")
        if kind == "subscription" and "monthly_allowance" in item and "year" not in terms:
            raise ValueError("monthly_allowance requires an annual offer")
        for term in sorted(terms, key=lambda value: {"month": 0, "year": 1, "once": 0}[value]):
            prices = terms[term]
            if not isinstance(prices, dict) or "chf" not in prices or set(prices) - {"chf", "eur"}:
                raise ValueError("price must contain chf and optional eur only")
            for currency, amount in prices.items():
                _positive(amount, currency)
            allowance = item.get("monthly_allowance", 0) if term == "year" or kind == "team_subscription" else item.get("token_allowance", 0)
            plans.append(Plan(key=key, kind=kind, name=item["name"], amount_cents=prices["chf"],
                interval=term if kind in ("subscription", "object_subscription", "team_subscription") else None,
                term_months=item.get("term_months"), seats=item.get("seats"), tokens=item.get("tokens"),
                member_limit=item.get("member_limit"),
                token_allowance=allowance, tax_code=item["tax_code"], available=item.get("available", True),
                prices=dict(prices), offer_revision=revision,
                cadence="monthly_installments" if term == "year" and kind == "subscription" else None))
    return tuple(plans)


def accept_validated_catalogue_snapshot(*, app, scope, revision, content):
    """Validate before recording so a rejected delivery cannot replace the last good one."""
    plans = validate_offer_snapshot(content, scope, revision)
    from .models import PublishedCatalogue
    other_scope = "packages" if scope == "offers" else "offers"
    other = PublishedCatalogue.objects.filter(app=app, scope=other_scope).order_by("-revision").first()
    if other:
        other_plans = validate_offer_snapshot(other.content, other_scope, other.revision)
        if {plan.key for plan in plans} & {plan.key for plan in other_plans}:
            raise ValueError("offer keys must be unique across catalogue scopes")
    from .published_catalogue import accept_catalogue_snapshot
    from django.db import transaction
    from .models import PublishedPriceIdentity
    from .published_prices import price_reference, term_for
    with transaction.atomic():
        snapshot, created = accept_catalogue_snapshot(app=app, scope=scope, revision=revision, content=content)
        for plan in plans:
            for currency, amount in plan.prices.items():
                ref = price_reference(app, plan.key, term_for(plan), currency, revision, amount)
                identity, _ = PublishedPriceIdentity.objects.get_or_create(
                    catalogue=snapshot, offer_key=plan.key, term=term_for(plan), currency=currency,
                    defaults={"amount_minor": amount, "price_ref": ref})
                if (identity.amount_minor, identity.price_ref) != (amount, ref):
                    raise ValueError("published_price_identity_conflict")
        return snapshot, created


def load_published_plans(app):
    from .models import PublishedCatalogue
    plans = []
    keys = set()
    for scope in ("offers", "packages"):
        snapshot = PublishedCatalogue.objects.filter(app=app, scope=scope).order_by("-revision").first()
        if snapshot:
            scoped = validate_offer_snapshot(snapshot.content, scope, snapshot.revision)
            scoped_keys = {plan.key for plan in scoped}
            if keys & scoped_keys:
                raise ValueError("offer keys must be unique across catalogue scopes")
            keys.update(scoped_keys)
            plans.extend(scoped)
    return tuple(plans)
