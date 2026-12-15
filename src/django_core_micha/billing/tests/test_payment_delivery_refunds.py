from copy import deepcopy
from datetime import datetime, timedelta

import pytest

from django_core_micha.billing.installments import issue_due_installments
from django_core_micha.billing.models import (AnnualInstallment, Contract, ContractPayment,
    PaymentDelivery, Refund, Subscription, TokenEntry)
from django_core_micha.billing.payment_delivery import apply_delivery
from django_core_micha.billing.tests.central_fakes import catalogue, identity_for
from django_core_micha.billing.tests.test_payment_delivery import sale
from django_core_micha.billing.tests.test_payment_delivery_team import recurring_team_sale

pytestmark = pytest.mark.django_db


def confirmed(payload, amount, *, seq=2, kind="refund_confirmed", refund_id=""):
    result = deepcopy(payload)
    result.update(delivery_id=f"refund-{seq}-{kind}", sequence=seq, kind=kind,
                  refund_minor=amount, refund_id=refund_id)
    return result


def eur_sale(sale, term="month"):
    payload, attempt, _ = sale(term)
    identity = identity_for("sample", payload["price"]["offer_key"], term, "eur", 1)
    attempt.stripe_price_id = identity.price_ref
    attempt.save(update_fields=("stripe_price_id",))
    payload["price"].update(currency="eur", price_ref=identity.price_ref,
                            amount_minor=identity.amount_minor)
    payload.update(currency="eur", amount_paid_minor=identity.amount_minor)
    return payload


def test_eur_refund_replay_and_unrelated_purchase(sale):
    subscription = eur_sale(sale)
    package = eur_sale(sale, "once")
    assert apply_delivery(subscription) == apply_delivery(package) == "applied"
    refund = confirmed(subscription, 900)
    assert apply_delivery(refund) == "applied"
    assert apply_delivery(refund) == "duplicate"
    duplicate = deepcopy(refund)
    duplicate.update(delivery_id="duplicate-refund", sequence=3)
    assert apply_delivery(duplicate) == "duplicate"
    assert list(TokenEntry.objects.filter(kind__in=("grant", "purchase")).order_by("kind").values_list("remaining", flat=True)) == [0, 100]
    payment = ContractPayment.objects.get(stripe_payment_intent_id=subscription["payment_ref"])
    assert payment.refunded_cents == 900
    assert list(Refund.objects.values_list("amount_cents", "currency", "status")) == [(900, "eur", "succeeded")]


def test_two_partial_refunds(sale, monkeypatch):
    payload, _, _ = sale("year")
    start = datetime.fromisoformat(payload["term_start"])
    monkeypatch.setattr("django_core_micha.billing.installments.timezone.now", lambda: start)
    amount = payload["amount_paid_minor"]
    assert apply_delivery(payload) == "applied"
    before = list(AnnualInstallment.objects.values_list("status", flat=True))
    balance = sum(TokenEntry.objects.filter(remaining__isnull=False).values_list("remaining", flat=True))
    first = confirmed(payload, 300)
    second = confirmed(payload, amount - 300, seq=3)
    assert apply_delivery(first) == "applied"
    assert apply_delivery(first) == "duplicate"
    assert sum(TokenEntry.objects.filter(remaining__isnull=False).values_list("remaining", flat=True)) == balance
    assert list(AnnualInstallment.objects.values_list("status", flat=True)) == before
    assert apply_delivery(second) == "applied"
    assert apply_delivery(second) == "duplicate"
    assert sum(TokenEntry.objects.filter(remaining__isnull=False).values_list("remaining", flat=True)) == 0
    sub = Subscription.objects.get()
    assert issue_due_installments(sub, now=datetime.fromisoformat(payload["term_start"]) + timedelta(days=40)) == []
    assert not AnnualInstallment.objects.filter(index__gt=0, status="granted").exists()
    assert ContractPayment.objects.get().refunded_cents == amount
    assert Refund.objects.count() == 2
    assert TokenEntry.objects.filter(kind="expiry").count() == 1


@pytest.mark.parametrize("change,reason", [
    ({"refund_minor": 901}, "refund_exceeds_payment"),
    ({"refund_minor": 0}, "refund_exceeds_payment"),
    ({"currency": "chf"}, "refund_currency_mismatch"),
    ({"payment_ref": "other"}, "payment_binding"),
])
def test_invalid_refunds(sale, change, reason):
    payload = eur_sale(sale)
    assert apply_delivery(payload) == "applied"
    refund = confirmed(payload, 100)
    refund.update(change)
    assert apply_delivery(refund) == "rejected"
    assert PaymentDelivery.objects.get(delivery_id=refund["delivery_id"]).reason == reason
    assert ContractPayment.objects.get().refunded_cents == 0
    assert not Refund.objects.exists()


def test_annual_refund_stops_future_windows(sale, monkeypatch):
    payload, _, _ = sale("year")
    start = datetime.fromisoformat(payload["term_start"])
    monkeypatch.setattr("django_core_micha.billing.installments.timezone.now", lambda: start)
    assert apply_delivery(payload) == "applied"
    refund = confirmed(payload, payload["amount_paid_minor"])
    refund["occurred_at"] = (start + timedelta(days=5)).isoformat()
    assert apply_delivery(refund) == "applied"
    sub = Subscription.objects.get()
    assert sub.status == "canceled"
    assert AnnualInstallment.objects.filter(status="ended").count() == 11
    assert AnnualInstallment.objects.filter(grant__isnull=False).count() == 1
    assert issue_due_installments(sub, now=start + timedelta(days=40)) == []


def test_package_refund_preserves_subscription(sale):
    sub, _, _ = sale()
    package, _, _ = sale("once")
    assert apply_delivery(sub) == apply_delivery(package) == "applied"
    assert apply_delivery(confirmed(package, package["amount_paid_minor"])) == "applied"
    assert TokenEntry.objects.get(kind="grant").remaining == 20
    assert TokenEntry.objects.get(kind="purchase").remaining == 0


def test_withdrawal_ends_entitlement_once(sale):
    payload, _, _ = sale()
    assert apply_delivery(payload) == "applied"
    withdrawal = confirmed(payload, 500, kind="withdrawal_confirmed")
    assert apply_delivery(withdrawal) == "applied"
    assert apply_delivery(withdrawal) == "duplicate"
    assert Contract.objects.get().status == "withdrawn"
    assert Subscription.objects.get().status == "canceled"
    assert Refund.objects.get().amount_cents == 500
    assert TokenEntry.objects.get(kind="grant").remaining == 0


def test_exhausted_credit_not_charged(sale):
    payload, _, _ = sale()
    assert apply_delivery(payload) == "applied"
    grant = TokenEntry.objects.get(kind="grant")
    grant.remaining = 0
    grant.save(update_fields=("remaining",))
    assert apply_delivery(confirmed(payload, 100)) == "applied"
    assert not TokenEntry.objects.filter(kind="expiry").exists()


def test_monthly_partial_then_full_refund_ends_subscription(sale):
    payload, _, _ = sale()
    assert apply_delivery(payload) == "applied"
    partial = confirmed(payload, 100)
    assert apply_delivery(partial) == "applied"
    sub = Subscription.objects.get()
    assert sub.status == "active" and sub.ended_at is None
    full = confirmed(payload, payload["amount_paid_minor"] - 100, seq=3)
    assert apply_delivery(full) == "applied"
    assert apply_delivery(full) == "duplicate"
    sub.refresh_from_db()
    assert sub.status == "canceled" and sub.ended_at == datetime.fromisoformat(full["occurred_at"])
    assert not sub.cancel_at_period_end
    assert Contract.objects.get().status == "ended"


def test_full_refund_of_an_earlier_term_keeps_the_current_term(sale):
    first, _, _ = sale()
    assert apply_delivery(first) == "applied"
    second = {**first, "delivery_id": "renewal-2", "sequence": 2, "payment_ref": "renewal-2",
              "term_start": first["term_end"], "term_end": "2026-03-01T00:00:00+00:00"}
    assert apply_delivery(second) == "applied"
    assert apply_delivery(confirmed(first, first["amount_paid_minor"], seq=3)) == "applied"
    sub = Subscription.objects.get()
    assert sub.status == "active" and sub.ended_at is None
    assert Contract.objects.get().status != "ended"


@pytest.mark.parametrize("kind", ["refund_confirmed", "withdrawal_confirmed"])
def test_recurring_team_reversal_after_renewal_is_term_scoped(recurring_team_sale, monkeypatch, kind):
    from django_core_micha.billing.installment_schedule import boundary
    from django_core_micha.billing.models import TeamPaidTerm, TeamTermInstallment
    from django_core_micha.billing.team_grants import grant_due

    _, _, first = recurring_team_sale("month")
    assert apply_delivery(first) == "applied"
    start = datetime.fromisoformat(first["term_end"])
    monkeypatch.setattr("django_core_micha.billing.payment_delivery.timezone.now", lambda: start)
    renewal = {**first, "delivery_id": "team-renewal", "sequence": 2,
        "payment_ref": "team-renewal-payment", "term_start": start.isoformat(),
        "term_end": boundary(datetime.fromisoformat(first["term_start"]), 2).isoformat(), "occurred_at": start.isoformat()}
    assert apply_delivery(renewal) == "applied"
    partial = confirmed(first, 100, seq=3)
    assert apply_delivery(partial) == "applied"
    old, current = list(TeamPaidTerm.objects.order_by("starts_at"))
    assert old.ended_at is None
    reversal = confirmed(first, first["amount_paid_minor"] - 100, seq=4, kind=kind)
    assert apply_delivery(reversal) == "applied"
    assert apply_delivery(reversal) == "duplicate"
    old.refresh_from_db()
    current.refresh_from_db()
    assert old.ended_at is not None and current.ended_at is None
    assert TeamTermInstallment.objects.get(term=old).grant.remaining == 0
    assert TeamTermInstallment.objects.get(term=current).grant.remaining == 10000
    assert grant_due(old, now=start) == []
    assert Contract.objects.get().status == "active"
    assert current.package.ends_at == current.ends_at


def test_recurring_annual_full_refund_stops_grants(recurring_team_sale):
    from django_core_micha.billing.models import TeamPaidTerm
    from django_core_micha.billing.team_grants import grant_due

    _, _, payload = recurring_team_sale("year")
    assert apply_delivery(payload) == "applied"
    refund = confirmed(payload, payload["amount_paid_minor"])
    assert apply_delivery(refund) == "applied"
    term = TeamPaidTerm.objects.get()
    assert term.ended_at is not None
    assert grant_due(term, now=datetime.fromisoformat(payload["term_start"]) + timedelta(days=40)) == []
    assert not TokenEntry.objects.filter(kind="grant", remaining__gt=0).exists()
