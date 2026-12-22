"""Reusable synthetic central payment transport and catalogue fixtures."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import quote

import pytest
import yaml

from django_core_micha.billing import central_payments, stripe_service
from django_core_micha.billing.tests.catalogue_support import seed_published_catalogue


SUBSCRIPTION_KINDS = ("personal_monthly", "team_monthly")


class FakeCentral:
    """Answers the central v1 API; ``purchases`` is the list the purchase endpoints serve.

    As the real service, a checkout knows its product from the catalogue (the stored configuration state), refuses a
    second subscription of a kind the account already has pending or running and holds a new one as pending.
    """

    def __init__(self, purchases=()):
        self.calls = []
        self.sessions = {}
        self.purchases = list(purchases)

    def __call__(self, method, path, body, headers, timeout):
        self.calls.append((method, path, None if body is None else dict(body), dict(headers), timeout))
        if method == "GET" and path == "/v1/purchases/":
            return 200, {"purchases": [dict(item) for item in self.purchases]}
        parts = path.strip("/").split("/")
        if method == "POST" and parts[:2] == ["v1", "purchases"] and parts[3:] in (["cancel"], ["resume"]):
            item = next((row for row in self.purchases if quote(row["id"], safe="") == parts[2]), None)
            if item is None:
                return 404, {"code": "purchase_not_found"}
            item["status"] = "cancel_scheduled" if parts[3] == "cancel" else "active"
            return 200, dict(item)
        if method == "POST" and path == "/v1/checkouts":
            # as the real service: exactly the six fields, a locale of de, en or fr, and no session end
            if (set(body) != {"purchase_ref", "product_id", "account_ref", "currency", "locale", "return_context"}
                    or body["currency"] not in ("chf", "usd", "eur") or body["locale"] not in ("de", "en", "fr")):
                return 400, {"code": "payments_refused"}
            return self._checkout(body)
        return 404, {"code": "not_found"}

    def _checkout(self, body):
        from django_core_micha.billing.purchase_catalogue import entry
        reference = body["purchase_ref"]
        if reference in self.sessions:  # a repeat answers the same session, another body under it is refused
            known, result = self.sessions[reference]
            return (200, result) if known == body else (409, {"code": "idempotency_key_reused"})
        product = entry(body["product_id"])
        if product is None:
            return 404, {"code": "unknown_product"}
        kind = product["kind"]
        if kind in SUBSCRIPTION_KINDS and any(
                item["account_ref"] == body["account_ref"] and item["kind"] == kind
                and item["status"] in ("pending", "active", "cancel_scheduled") for item in self.purchases):
            return 409, {"code": "already_subscribed"}
        self.purchases.append({"id": "pur-" + reference, "account_ref": body["account_ref"],
            "product_id": body["product_id"], "kind": kind, "status": "pending", "period_start": None,
            "period_end": None, "tokens_per_period": product.get("tokens") or 0,
            "updated_at": datetime.now(timezone.utc).isoformat()})
        result = {"provider_ref": "provider-" + reference, "url": "https://example.test/checkout",
                  "expires_at": None}
        self.sessions[reference] = (dict(body), result)
        return 200, result


def install(monkeypatch, settings):
    settings.BCO_PAYMENTS_URL = "https://bco.example.test"
    settings.DCM_AI_POLICY_ENROLLMENT_CREDENTIAL = "synthetic-credential"
    settings.BCO_PAYMENTS_ENVIRONMENT = "test"
    fake = FakeCentral()
    monkeypatch.setattr(central_payments, "_transport", fake)
    def forbidden():
        raise AssertionError("direct Stripe access in central mode")
    monkeypatch.setattr(stripe_service, "_stripe", forbidden)
    return fake


def quiet_stripe(monkeypatch, subscriptions=()):
    """A Stripe account that lists ``subscriptions`` and has no events or refunds; anything else fails."""
    def listing(rows):
        return SimpleNamespace(list=lambda **kwargs: SimpleNamespace(auto_paging_iter=lambda: iter(list(rows))))
    stripe = SimpleNamespace(Subscription=listing(subscriptions), Event=listing(()), Refund=listing(()))
    monkeypatch.setattr(stripe_service, "_stripe", lambda: stripe)


def purchase(user, *, purchase_id="pur_1", product_id="personal", kind="personal_monthly", status="active",
             tokens=100, start=None, end=None, updated=None):
    """One item of the central purchase list."""
    now = datetime.now(timezone.utc)
    start = start or now - timedelta(days=1)
    end = end or start + timedelta(days=30)
    return {"id": purchase_id, "account_ref": str(user.pk), "product_id": product_id, "kind": kind,
            "status": status, "period_start": start.isoformat(), "period_end": end.isoformat(),
            "tokens_per_period": tokens, "updated_at": (updated or now).isoformat()}


def subscription_entry(product_id="personal", *, features=("chat",), tokens=100):
    return {"id": product_id, "kind": "personal_monthly", "name": product_id, "prices": {"chf": 1000},
            "tokens": tokens, "features": list(features)}


def seed_entries(*entries, app_id="test-app", environment="test"):
    """Store an app configuration state whose catalogue holds ``entries``."""
    from tests.ai_config_support import store_config
    return store_config(app_id=app_id, environment=environment, catalogue=list(entries))


def declare_features(settings, *keys):
    settings.DCM_BILLING_FEATURES = [{"key": key, "label": key.title()} for key in keys]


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


@pytest.fixture
def catalogue(tmp_path, settings):
    path = tmp_path / "billing.yaml"
    path.write_text(yaml.safe_dump({"app": "sample", "catalogue": "published", "token_rates": {}}))
    settings.DCM_BILLING_APP = "sample"
    settings.DCM_BILLING_FILE = path
    offer = {"key": "personal", "kind": "subscription", "name": "Personal", "tax_code": "tx",
             "token_allowance": 20, "monthly_allowance": 30,
             "prices": {"month": {"chf": 1000, "eur": 900}, "year": {"chf": 10000}}}
    seed_published_catalogue(app="sample", scope="offers", revision=1, content={"offers": [offer]})
    package = {"key": "tokens", "kind": "token_package", "name": "Tokens", "tax_code": "tx",
               "tokens": 100, "prices": {"once": {"chf": 500, "eur": 450}}}
    seed_published_catalogue(app="sample", scope="packages", revision=1, content={"offers": [package]})
    return None, offer
