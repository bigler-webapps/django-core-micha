"""Test seeding of the published catalogue tables (the removed BCO push acceptor, without its delivery path)."""
from django.db import transaction

from django_core_micha.billing.offer_catalogue import validate_offer_snapshot
from django_core_micha.billing.published_catalogue import accept_catalogue_snapshot
from django_core_micha.billing.published_prices import price_reference, term_for


def seed_published_catalogue(*, app, scope, revision, content):
    """Validate, then record a catalogue revision and its price identities; returns ``(snapshot, created)``."""
    from django_core_micha.billing.models import PublishedCatalogue, PublishedPriceIdentity

    plans = validate_offer_snapshot(content, scope, revision)
    other_scope = "packages" if scope == "offers" else "offers"
    other = PublishedCatalogue.objects.filter(app=app, scope=other_scope).order_by("-revision").first()
    if other:
        other_plans = validate_offer_snapshot(other.content, other_scope, other.revision)
        if {plan.key for plan in plans} & {plan.key for plan in other_plans}:
            raise ValueError("offer keys must be unique across catalogue scopes")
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
