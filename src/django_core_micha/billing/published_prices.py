"""Deterministic local identities for published prices."""
import hashlib


def term_for(plan):
    return plan.interval or "once"


def price_reference(app, offer_key, term, currency, revision, amount_minor):
    value = f"{app}|{offer_key}|{term}|{currency}|{revision}|{amount_minor}"
    return "dcmp_" + hashlib.sha256(value.encode("utf-8")).hexdigest()[:40]
