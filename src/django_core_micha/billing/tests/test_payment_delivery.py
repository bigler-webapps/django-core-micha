from copy import deepcopy
from datetime import datetime, timezone as utc

import pytest

from django_core_micha.billing.installment_schedule import boundary, windows
from django_core_micha.billing.models import (AnnualInstallment, CheckoutAttempt, Contract,
    ContractPayment, PaymentDelivery, Purchase, Subscription, TokenEntry)
from django_core_micha.billing.offer_catalogue import accept_validated_catalogue_snapshot
from django_core_micha.billing.payment_delivery import apply_delivery
from django_core_micha.billing.tests.central_fakes import catalogue, identity_for, install

pytestmark = pytest.mark.django_db


@pytest.fixture
def sale(catalogue, settings, monkeypatch, django_user_model):
    install(monkeypatch, settings)
    user = django_user_model.objects.create_user(username="payer")

    def make(term="month"):
        key = "tokens" if term == "once" else "personal"
        identity = identity_for("sample", key, term, "chf", 1)
        attempt = CheckoutAttempt.objects.create(reference="checkout-" + term, user=user,
            app="sample", plan_key=key, context="personal", idempotency_key=term,
            stripe_price_id=identity.price_ref)
        start = datetime(2026, 1, 1, tzinfo=utc.utc)
        end = boundary(start, 12 if term == "year" else 1)
        payload = {"version": 1, "delivery_id": "delivery-" + term, "app": "sample",
            "environment": "test", "purchase_ref": attempt.reference, "contract_ref": "contract-" + term,
            "sequence": 1, "kind": "payment_confirmed", "payer_ref": str(user.pk),
            "beneficiary": {"type": "personal", "id": str(user.pk)},
            "price": {"offer_key": key, "term": term, "currency": "chf", "offer_revision": 1,
                      "price_ref": identity.price_ref, "amount_minor": identity.amount_minor},
            "term_start": start.isoformat(), "term_end": end.isoformat(), "payment_ref": "payment-" + term,
            "amount_paid_minor": identity.amount_minor, "currency": "chf", "occurred_at": start.isoformat()}
        return payload, attempt, identity
    return make


def test_monthly_confirmation(sale):
    payload, attempt, identity = sale()
    assert apply_delivery(payload) == "applied"
    sub = Subscription.objects.get()
    assert sub.stripe_price_id == identity.price_ref
    assert sub.paid_term_start == sub.current_period_start
    assert sub.paid_term_end == sub.current_period_end
    assert TokenEntry.objects.get().amount == 20
    assert Contract.objects.get().published_price == identity
    payment = ContractPayment.objects.get()
    assert (payment.stripe_payment_intent_id, payment.currency) == ("payment-month", "chf")
    attempt.refresh_from_db()
    assert attempt.status == "paid"
    assert PaymentDelivery.objects.get().applied_at is not None


def test_monthly_calendar_boundary(sale):
    payload, _, _ = sale()
    payload.update(term_start="2026-01-31T00:00:00+00:00", term_end="2026-03-12T00:00:00+00:00")
    assert apply_delivery(payload) == "rejected"
    assert PaymentDelivery.objects.get().reason == "term"
    payload.update(delivery_id="valid", term_end="2026-02-28T00:00:00+00:00")
    assert apply_delivery(payload) == "applied"


def test_effect_duplicate_consumes_only_next_sequence(sale):
    first, _, _ = sale()
    assert apply_delivery(first) == "applied"
    future = {**first, "delivery_id": "future", "sequence": 9}
    assert apply_delivery(future) == "duplicate"
    successor = {**first, "delivery_id": "successor", "sequence": 3, "kind": "payment_failed", "payment_ref": "other"}
    assert apply_delivery(successor) == "pending"
    duplicate = {**first, "delivery_id": "next", "sequence": 2}
    assert apply_delivery(duplicate) == "duplicate"
    assert PaymentDelivery.objects.get(delivery_id="future").reason == "effect"
    assert PaymentDelivery.objects.get(delivery_id="next").reason == "effect_consumed"
    assert PaymentDelivery.objects.get(delivery_id="successor").status == "applied"


def test_annual_installments(sale, monkeypatch):
    payload, _, _ = sale("year")
    start = datetime.fromisoformat(payload["term_start"])
    monkeypatch.setattr("django_core_micha.billing.installments.timezone.now", lambda: start)
    assert apply_delivery(payload) == "applied"
    sub = Subscription.objects.get()
    assert len(windows(sub.paid_term_start, sub.paid_term_end)) == 12
    installment = AnnualInstallment.objects.get()
    assert installment.index == 0 and installment.due_at == start
    assert TokenEntry.objects.get().amount == 30
    assert ":installment:" in TokenEntry.objects.get().reference


def test_package_purchase_belongs_to_payer(sale, django_user_model):
    payload, attempt, _ = sale("once")
    other = django_user_model.objects.create_user(username="other")
    assert apply_delivery(payload) == "applied"
    entry = TokenEntry.objects.get()
    assert entry.account.user == attempt.user and entry.amount == 100
    assert not TokenEntry.objects.filter(account__user=other).exists()
    assert Purchase.objects.get().kind == "token_package"
    assert Contract.objects.get().app == "sample"


@pytest.mark.parametrize("path,value", [
    (("version",), 2), (("app",), "wrong"), (("environment",), "wrong"),
    (("payer_ref",), "999"), (("purchase_ref",), "missing"),
    (("amount_paid_minor",), 1), (("currency",), "eur"),
    (("price", "amount_minor"), 1), (("price", "currency"), "eur"),
    (("price", "price_ref"), "unknown"), (("price", "offer_revision"), 2),
    (("price", "offer_revision"), 999), (("price", "offer_key"), "wrong"),
    (("price", "term"), "year"),
])
def test_invalid_delivery_rejected(sale, path, value):
    payload, _, _ = sale()
    target = payload
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    assert apply_delivery(payload) == "rejected"
    assert PaymentDelivery.objects.get().reason
    assert not TokenEntry.objects.exists() and not Contract.objects.exists()


def test_unknown_attempt_identity_rejected(sale):
    payload, attempt, _ = sale()
    attempt.stripe_price_id = "unknown"
    attempt.save(update_fields=("stripe_price_id",))
    assert apply_delivery(payload) == "rejected"
    assert PaymentDelivery.objects.get().reason == "identity"


def test_legacy_subscription_rejected(sale):
    payload, attempt, _ = sale()
    Subscription.objects.create(user=attempt.user, plan_key="personal", status="active",
                                stripe_subscription_id=payload["contract_ref"])
    assert apply_delivery(payload) == "rejected"
    assert PaymentDelivery.objects.get().reason == "legacy_contract"
    assert not TokenEntry.objects.exists()


def test_duplicate_delivery_and_effect(sale):
    payload, _, _ = sale()
    assert apply_delivery(payload) == "applied"
    assert apply_delivery(payload) == "duplicate"
    other = deepcopy(payload)
    other["delivery_id"] = "different"
    assert apply_delivery(other) == "duplicate"
    assert PaymentDelivery.objects.count() == 2
    assert TokenEntry.objects.count() == ContractPayment.objects.count() == 1


def test_original_revision_survives_catalogue_update(sale, catalogue):
    payload, _, identity = sale()
    offer = deepcopy(catalogue[1])
    offer["token_allowance"] = 99
    offer["prices"]["month"]["chf"] = 1200
    accept_validated_catalogue_snapshot(app="sample", scope="offers", revision=2, content={"offers": [offer]})
    assert apply_delivery(payload) == "applied"
    assert TokenEntry.objects.get().amount == 20
    assert Contract.objects.get().published_price == identity


def test_out_of_order_is_held_and_drained(sale):
    first, _, _ = sale()
    second = deepcopy(first)
    second.update(delivery_id="second", sequence=2, payment_ref="payment-2",
                  term_start=first["term_end"], term_end=boundary(datetime.fromisoformat(first["term_end"]), 1).isoformat())
    assert apply_delivery(second) == "pending"
    assert not TokenEntry.objects.exists()
    assert apply_delivery(first) == "applied"
    assert list(PaymentDelivery.objects.order_by("sequence").values_list("status", flat=True)) == ["applied", "applied"]
    assert TokenEntry.objects.count() == ContractPayment.objects.count() == 2


def test_unsupported_kind_is_rejected_after_gap(sale):
    first, _, _ = sale()
    second = deepcopy(first)
    second.update(delivery_id="second", sequence=2, kind="not_a_delivery_kind", payment_ref="second")
    assert apply_delivery(second) == "pending"
    assert apply_delivery(first) == "applied"
    row = PaymentDelivery.objects.get(delivery_id="second")
    assert (row.status, row.reason) == ("rejected", "unsupported_kind")
    assert TokenEntry.objects.count() == 1


@pytest.mark.parametrize("start,end", [("2026-03-01", "2026-04-01"), ("2025-12-01", "2026-01-01")])
def test_renewal_rejects_noncontiguous_terms(sale, start, end):
    first, _, _ = sale()
    assert apply_delivery(first) == "applied"
    renewal = {**first, "delivery_id": "renewal", "sequence": 2, "payment_ref": "renewal",
               "term_start": start + "T00:00:00+00:00", "term_end": end + "T00:00:00+00:00"}
    assert apply_delivery(renewal) == "rejected"
    assert PaymentDelivery.objects.get(delivery_id="renewal").reason == "term_gap"
    assert Subscription.objects.get().current_period_end.isoformat() == first["term_end"]
    assert ContractPayment.objects.count() == TokenEntry.objects.count() == 1
    assert apply_delivery(first) == "duplicate"


def test_contiguous_renewal_applies(sale):
    first, _, _ = sale()
    assert apply_delivery(first) == "applied"
    renewal = {**first, "delivery_id": "renewal", "sequence": 2, "payment_ref": "renewal",
               "term_start": first["term_end"], "term_end": "2026-03-01T00:00:00+00:00"}
    assert apply_delivery(renewal) == "applied"
    assert ContractPayment.objects.count() == 2
    assert Subscription.objects.get().current_period_end.isoformat() == renewal["term_end"]
    assert apply_delivery(first) == "duplicate"


def _renewal(first, seq, start, end):
    return {**first, "delivery_id": f"renewal-{seq}", "sequence": seq, "payment_ref": f"renewal-{seq}",
            "term_start": start + "T00:00:00+00:00", "term_end": end + "T00:00:00+00:00"}


def test_out_of_order_renewal_stays_pending_then_applies(sale):
    first, _, _ = sale()
    assert apply_delivery(first) == "applied"
    third = _renewal(first, 3, "2026-03-01", "2026-04-01")
    assert apply_delivery(third) == "pending"
    assert apply_delivery(_renewal(first, 2, "2026-02-01", "2026-03-01")) == "applied"
    assert ContractPayment.objects.count() == 3
    assert Subscription.objects.get().current_period_end.isoformat() == third["term_end"]
    assert apply_delivery(third) == "duplicate"
