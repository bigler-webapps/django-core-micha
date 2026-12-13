from django_core_micha.billing.tests.central_fakes import identity_for
from types import SimpleNamespace

import pytest
import yaml
from django.utils import timezone

from django_core_micha.billing import stripe_service
from django_core_micha.billing.models import Contract, ContractPayment, Purchase, PublishedPriceIdentity, TeamPackage, TokenEntry
from django_core_micha.billing.services import InsufficientTokens, debit_tokens, token_balance
from django_core_micha.billing.offer_catalogue import accept_validated_catalogue_snapshot
from django_core_micha.billing.published_fulfilment import PublishedFulfilmentError, resolve_published_sale

pytestmark = pytest.mark.django_db


@pytest.fixture
def sales(tmp_path, monkeypatch, settings, django_user_model):
    settings.DCM_BILLING_APP = "sample"
    settings.DCM_BILLING_FILE = tmp_path / "billing.yaml"
    settings.DCM_BILLING_FILE.write_text(yaml.safe_dump({"app": "sample", "catalogue": "published", "token_rates": {}}))
    user = django_user_model.objects.create_user(username="synthetic")
    common = {"name": "Offer", "tax_code": "tx"}
    offers = [dict(common, key="personal", kind="subscription", token_allowance=20,
                   prices={"month": {"chf": 1000, "eur": 900}})]
    packages = [dict(common, key="tokens", kind="token_package", tokens=100,
                     prices={"once": {"chf": 500, "eur": 450}}),
                dict(common, key="team", kind="team_package", seats=3, term_months=6, token_allowance=40,
                     prices={"once": {"chf": 5000, "eur": 4500}})]
    from django_core_micha.billing.tests.central_fakes import install
    install(monkeypatch, settings)
    for scope, items in (("offers", offers), ("packages", packages)):
        accept_validated_catalogue_snapshot(app="sample", scope=scope, revision=1, content={"offers": items})
    return user, None, offers


def binding(user, key, currency):
    identity = PublishedPriceIdentity.objects.get(offer_key=key, currency=currency)
    return {"app": "sample", "user_id": str(user.pk), "plan_key": key, "offer_key": key,
            "term": identity.term, "currency": currency, "offer_revision": "1", "price_identity": str(identity.pk)}


@pytest.mark.parametrize("key", ["personal", "tokens", "team"])
@pytest.mark.parametrize("field,value", [("currency", "usd"), ("offer_revision", "9"), ("price_identity", "999999")])
def test_tampered_binding_grants_nothing(sales, key, field, value):
    user = sales[0]
    identity = PublishedPriceIdentity.objects.get(offer_key=key, currency="eur")
    metadata = binding(user, key, "eur")
    metadata[field] = value
    with pytest.raises(PublishedFulfilmentError, match="published_binding_mismatch"):
        resolve_published_sale(identity.price_ref, metadata)
    assert not TokenEntry.objects.exists()


def test_original_revision_is_used_after_change(sales):
    user, _, offers = sales
    identity = PublishedPriceIdentity.objects.get(offer_key="personal", currency="chf")
    metadata = binding(user, "personal", "chf")
    offers[0]["token_allowance"] = 99
    offers[0]["prices"]["month"]["chf"] = 1200
    accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=2, content={"offers": offers})
    assert resolve_published_sale(identity.price_ref, metadata).token_allowance == 20
    assert resolve_published_sale("legacy_price", {}) is None


def test_legacy_subscription_does_not_resolve_published_plan(sales):
    assert resolve_published_sale("legacy_price", {"plan_key": "personal"}) is None
