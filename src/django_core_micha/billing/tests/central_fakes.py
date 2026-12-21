"""Reusable synthetic central payment transport."""
from django_core_micha.billing import central_payments, stripe_service


class FakeCentral:
    def __init__(self):
        self.calls = []
        self.sessions = {}

    def __call__(self, method, path, body, headers, timeout):
        self.calls.append((method, path, body.copy(), headers.copy(), timeout))
        if path == "/v1/checkouts":
            reference = body["purchase_ref"]
            if reference in self.sessions and self.sessions[reference][0] != body:
                return 409, {"code": "idempotency_key_reused"}
            result = {"provider_ref": "provider-" + reference, "url": "https://example.test/checkout", "expires_at": None}
            self.sessions.setdefault(reference, (body.copy(), result))
            return 200, result
        if path == "/v1/deliveries/pull":
            return 200, {"deliveries": []}
        return 200, {}


def install(monkeypatch, settings):
    settings.BCO_PAYMENTS_URL = "https://bco.example.test"
    settings.BCO_PAYMENTS_TOKEN = "synthetic-token"
    settings.BCO_PAYMENTS_ENVIRONMENT = "test"
    fake = FakeCentral()
    monkeypatch.setattr(central_payments, "_transport", fake)
    def forbidden():
        raise AssertionError("direct Stripe access in central mode")
    monkeypatch.setattr(stripe_service, "_stripe", forbidden)
    return fake


def identity_for(app, offer_key, term, currency, revision):
    """Return the accepted identity, reconstructing it only when absent."""
    from django_core_micha.billing.models import PublishedCatalogue, PublishedPriceIdentity
    from django_core_micha.billing.published_prices import price_reference
    catalogue = PublishedCatalogue.objects.get(app=app, revision=revision,
        scope="packages" if term == "once" else "offers")
    offer = next(item for item in catalogue.content["offers"] if item["key"] == offer_key)
    amount = offer["prices"][term][currency]
    ref = price_reference(app, offer_key, term, currency, revision, amount)
    identity, _ = PublishedPriceIdentity.objects.get_or_create(
        catalogue=catalogue, offer_key=offer_key, term=term, currency=currency,
        defaults={"amount_minor": amount, "price_ref": ref})
    return identity


import pytest
import yaml
from django_core_micha.billing.tests.catalogue_support import seed_published_catalogue


@pytest.fixture
def catalogue(tmp_path, settings):
    path = tmp_path / "billing.yaml"
    path.write_text(yaml.safe_dump({"app": "sample", "catalogue": "published", "token_rates": {}}))
    settings.DCM_BILLING_APP = "sample"
    settings.DCM_BILLING_PLAN_FEATURES = lambda app, plan: set()
    settings.DCM_BILLING_FILE = path
    offer = {"key": "personal", "kind": "subscription", "name": "Personal", "tax_code": "tx",
             "token_allowance": 20, "monthly_allowance": 30,
             "prices": {"month": {"chf": 1000, "eur": 900}, "year": {"chf": 10000}}}
    seed_published_catalogue(app="sample", scope="offers", revision=1, content={"offers": [offer]})
    package = {"key": "tokens", "kind": "token_package", "name": "Tokens", "tax_code": "tx",
               "tokens": 100, "prices": {"once": {"chf": 500, "eur": 450}}}
    seed_published_catalogue(app="sample", scope="packages", revision=1, content={"offers": [package]})
    return None, offer
