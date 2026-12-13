"""Resolve published sales against their immutable offer revision (central deliveries only)."""
from django.conf import settings

from .models import PublishedPriceIdentity
from .offer_catalogue import validate_offer_snapshot
from .published_prices import term_for

PUBLISHED_METADATA_KEYS = ("offer_key", "term", "currency", "offer_revision", "price_identity")


class PublishedFulfilmentError(ValueError):
    """A published sale cannot be safely fulfilled."""


def references_published_offer(price_ids, metadata):
    """True for anything that points at a published offer; Stripe events for it are never fulfilled."""
    if any(key in (metadata or {}) for key in ("offer_key", "offer_revision", "price_identity")):
        return True
    refs = [value for value in price_ids if value]
    return bool(refs) and PublishedPriceIdentity.objects.filter(price_ref__in=refs).exists()


def resolve_published_sale(price_id, metadata):
    identities = list(PublishedPriceIdentity.objects.select_related("catalogue").filter(price_ref=price_id)[:2]) if price_id else []
    if not identities:
        return None
    if len(identities) != 1:
        raise PublishedFulfilmentError("ambiguous_price_identity")
    identity = identities[0]
    catalogue = identity.catalogue
    expected = {"offer_key": identity.offer_key, "term": identity.term,
                "currency": identity.currency, "offer_revision": str(catalogue.revision),
                "price_identity": str(identity.pk), "plan_key": identity.offer_key,
                "app": catalogue.app}
    if catalogue.app != getattr(settings, "DCM_BILLING_APP", "") or any(
        key in metadata and str(metadata[key]) != value for key, value in expected.items()
    ):
        raise PublishedFulfilmentError("published_binding_mismatch")
    try:
        plans = validate_offer_snapshot(catalogue.content, catalogue.scope, catalogue.revision)
        plan = next(p for p in plans if p.key == identity.offer_key and term_for(p) == identity.term)
        if plan.prices[identity.currency] != identity.amount_minor:
            raise ValueError
    except (ValueError, KeyError, StopIteration, TypeError):
        raise PublishedFulfilmentError("published_snapshot_mismatch") from None
    return plan
