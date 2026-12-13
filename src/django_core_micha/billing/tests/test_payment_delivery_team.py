from copy import deepcopy
from datetime import datetime, timezone
import json

import pytest
from django.test import RequestFactory

from django_core_micha.billing.models import (CheckoutAttempt, Contract, ContractPayment,
    PaymentDelivery, Subscription, TeamPackage, TokenEntry)
from django_core_micha.billing.offer_catalogue import accept_validated_catalogue_snapshot
from django_core_micha.billing.payment_delivery import apply_delivery
from django_core_micha.billing.tests.central_fakes import catalogue, identity_for, install
from django_core_micha.billing.views import checkout

pytestmark = pytest.mark.django_db


@pytest.fixture
def team_sale(catalogue, settings, monkeypatch, django_user_model):
    fake = install(monkeypatch, settings)
    user = django_user_model.objects.create_user(username="team-owner")
    team = {"key": "team", "kind": "team_package", "name": "Team", "tax_code": "tx",
            "seats": 4, "term_months": 3, "token_allowance": 80,
            "prices": {"once": {"chf": 3000}}}
    tokens = {"key": "tokens", "kind": "token_package", "name": "Tokens", "tax_code": "tx",
              "tokens": 100, "prices": {"once": {"chf": 500}}}
    accept_validated_catalogue_snapshot(app="sample", scope="packages", revision=2,
                                        content={"offers": [team, tokens]})

    def make(key="team", suffix=""):
        term = "month" if key == "personal" else "once"
        revision = 1 if key == "personal" else 2
        identity = identity_for("sample", key, term, "chf", revision)
        ref = key + suffix
        attempt = CheckoutAttempt.objects.create(reference="checkout-" + ref, user=user,
            app="sample", plan_key=key, context="default", idempotency_key=ref,
            stripe_price_id=identity.price_ref)
        start = datetime(2027, 1, 1, tzinfo=timezone.utc)
        end = datetime(2027, 2 if key == "personal" else 4, 1, tzinfo=timezone.utc)
        payload = {"version": 1, "delivery_id": "delivery-" + ref, "app": "sample",
            "environment": "test", "purchase_ref": attempt.reference, "contract_ref": "contract-" + ref,
            "sequence": 1, "kind": "payment_confirmed", "payer_ref": str(user.pk),
            "beneficiary": {"type": "team" if key == "team" else "personal", "id": str(user.pk)},
            "price": {"offer_key": key, "term": term, "currency": "chf", "offer_revision": revision,
                      "price_ref": identity.price_ref, "amount_minor": identity.amount_minor},
            "term_start": start.isoformat(), "term_end": end.isoformat(), "payment_ref": "payment-" + ref,
            "amount_paid_minor": identity.amount_minor, "currency": "chf", "occurred_at": start.isoformat()}
        return payload, identity
    return user, fake, make


def test_team_wrong_term_rejected(team_sale):
    _, _, make = team_sale
    payload, _ = make()
    payload["term_end"] = "2027-03-01T00:00:00+00:00"
    assert apply_delivery(payload) == "rejected"
    assert PaymentDelivery.objects.get().reason == "term"


def test_team_checkout_beneficiary(team_sale):
    user, fake, _ = team_sale
    request = RequestFactory().post("/checkout", json.dumps({"plan_key": "team", "term": "once",
        "currency": "chf", "offer_revision": 2}), content_type="application/json")
    request.user = user
    assert checkout(request).status_code == 200
    body = fake.calls[0][2]
    assert body["beneficiary"] == {"type": "team", "id": str(user.pk)}
    assert (body["offer_key"], body["term"], body["currency"], body["offer_revision"],
            body["price_ref"], body["amount_minor"]) == ("team", "once", "chf", 2,
                identity_for("sample", "team", "once", "chf", 2).price_ref, 3000)


def test_team_confirmation_and_isolation(team_sale):
    user, _, make = team_sale
    personal, _ = make("tokens")
    team, identity = make()
    assert apply_delivery(personal) == apply_delivery(team) == "applied"
    package = TeamPackage.objects.get()
    assert (package.owner, package.seats, package.stripe_ref) == (user, 4, team["contract_ref"])
    assert package.starts_at.isoformat() == team["term_start"]
    assert package.ends_at.isoformat() == team["term_end"]
    assert TokenEntry.objects.get(account__user=user, kind="purchase").remaining == 100
    assert TokenEntry.objects.get(account__team_package=package, kind="grant").remaining == 80
    contract = Contract.objects.get(stripe_object_id=team["contract_ref"])
    assert contract.published_price == identity and contract.kind == "team_package"
    assert ContractPayment.objects.get(contract=contract).currency == "chf"


@pytest.mark.parametrize("key,wrong", [("team", "personal"), ("personal", "team"), ("tokens", "team")])
def test_beneficiary_mismatch(team_sale, key, wrong):
    _, _, make = team_sale
    payload, _ = make(key)
    payload["beneficiary"]["type"] = wrong
    assert apply_delivery(payload) == "rejected"
    assert PaymentDelivery.objects.get().reason == "beneficiary_mismatch"
    assert not TokenEntry.objects.exists()


def test_team_out_of_order_and_duplicate(team_sale):
    _, _, make = team_sale
    first, _ = make()
    second = deepcopy(first)
    second.update(delivery_id="later", sequence=2, kind="cancellation_scheduled")
    assert apply_delivery(second) == "pending"
    assert apply_delivery(first) == "applied"
    assert apply_delivery(first) == "duplicate"
    assert list(PaymentDelivery.objects.order_by("sequence").values_list("status", flat=True)) == ["applied", "applied"]
    assert TeamPackage.objects.count() == TokenEntry.objects.count() == ContractPayment.objects.count() == 1


@pytest.mark.parametrize("kind", ["refund_confirmed", "withdrawal_confirmed"])
def test_team_refund_only_reverses_its_credit(team_sale, kind):
    user, _, make = team_sale
    personal, _ = make("tokens")
    first, _ = make()
    other, _ = make("team", "-other")
    for payload in (personal, first, other):
        assert apply_delivery(payload) == "applied"
    refund = deepcopy(first)
    refund.update(delivery_id="refund", sequence=2, kind=kind, refund_minor=3000)
    assert apply_delivery(refund) == "applied"
    assert apply_delivery(refund) == "duplicate"
    assert TokenEntry.objects.get(account__user=user, kind="purchase").remaining == 100
    assert TokenEntry.objects.get(account__team_package__stripe_ref=first["contract_ref"], kind="grant").remaining == 0
    assert TokenEntry.objects.get(account__team_package__stripe_ref=other["contract_ref"], kind="grant").remaining == 80


def test_personal_subscription_and_team_coexist(team_sale):
    _, _, make = team_sale
    personal, _ = make("personal")
    team, _ = make()
    assert apply_delivery(personal) == apply_delivery(team) == "applied"
    assert Subscription.objects.get().status == "active"
    assert TeamPackage.objects.count() == 1


@pytest.mark.parametrize("key", ["personal", "team"])
def test_purchase_reference_cannot_bind_another_contract(team_sale, key):
    _, _, make = team_sale
    first, _ = make(key)
    assert apply_delivery(first) == "applied"
    second = {**first, "delivery_id": "other-contract", "contract_ref": "other-contract", "payment_ref": "other-payment"}
    assert apply_delivery(second) == "rejected"
    assert PaymentDelivery.objects.get(delivery_id="other-contract").reason == "contract_binding"
    assert Contract.objects.count() == ContractPayment.objects.count() == TokenEntry.objects.count() == 1
    from django_core_micha.billing.models import Purchase
    assert Purchase.objects.count() == 1


def test_full_refund_of_earlier_team_term_keeps_package_when_later_term_paid(team_sale):
    _, _, make = team_sale
    first, _ = make()
    assert apply_delivery(first) == "applied"
    renewal = {**first, "delivery_id": "renewal", "sequence": 2, "payment_ref": "payment-renewal",
               "term_start": "2027-04-01T00:00:00+00:00", "term_end": "2027-07-01T00:00:00+00:00"}
    assert apply_delivery(renewal) == "applied"
    refund = {**first, "delivery_id": "refund-first", "sequence": 3, "kind": "refund_confirmed", "refund_minor": 3000}
    assert apply_delivery(refund) == "applied"
    assert Contract.objects.get(stripe_object_id=first["contract_ref"]).status != "ended"
    assert TeamPackage.objects.get(stripe_ref=first["contract_ref"]).ends_at.isoformat() != refund["occurred_at"]


def test_team_partial_then_full_refund_ends_only_package(team_sale):
    _, _, make = team_sale
    first, _ = make()
    other, _ = make("team", "-other")
    assert apply_delivery(first) == apply_delivery(other) == "applied"
    partial = {**first, "delivery_id": "partial", "sequence": 2, "kind": "refund_confirmed", "refund_minor": 100}
    assert apply_delivery(partial) == "applied"
    package = TeamPackage.objects.get(stripe_ref=first["contract_ref"])
    assert package.ends_at.isoformat() == first["term_end"]
    full = {**partial, "delivery_id": "full", "sequence": 3, "refund_minor": 2900}
    assert apply_delivery(full) == "applied"
    assert apply_delivery(full) == "duplicate"
    package.refresh_from_db()
    assert package.ends_at.isoformat() == full["occurred_at"]
    assert Contract.objects.get(stripe_object_id=first["contract_ref"]).status == "ended"
    assert TeamPackage.objects.get(stripe_ref=other["contract_ref"]).ends_at.isoformat() == other["term_end"]
