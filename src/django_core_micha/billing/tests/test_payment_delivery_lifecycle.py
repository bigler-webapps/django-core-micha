from copy import deepcopy
from datetime import datetime, timedelta

import pytest

from django_core_micha.billing.installment_schedule import boundary
from django_core_micha.billing.installments import issue_due_installments
from django_core_micha.billing.models import AnnualInstallment, Contract, ContractPayment, PaymentDelivery, Subscription, TokenEntry
from django_core_micha.billing.payment_delivery import apply_delivery
from django_core_micha.billing.services import credit_purchase, grant_tokens
from django_core_micha.billing.tests.central_fakes import catalogue
from django_core_micha.billing.tests.test_payment_delivery import sale

pytestmark = pytest.mark.django_db


def event(first, kind, sequence, **changes):
    result = deepcopy(first)
    result.update(delivery_id=f"{kind}-{sequence}", kind=kind, sequence=sequence,
                  payment_ref=f"payment-{sequence}", **changes)
    return result


def test_failed_renewal_then_confirmation(sale):
    first, _, _ = sale()
    assert apply_delivery(first) == "applied"
    sub = Subscription.objects.get()
    original = (sub.paid_term_start, sub.paid_term_end, sub.current_period_start, sub.current_period_end)
    start = datetime.fromisoformat(first["term_end"])
    failed = event(first, "payment_failed", 2, term_start=start.isoformat(),
                   term_end=boundary(start, 1).isoformat())
    assert apply_delivery(failed) == "applied"
    sub.refresh_from_db()
    assert sub.status == "past_due"
    assert (sub.paid_term_start, sub.paid_term_end, sub.current_period_start, sub.current_period_end) == original
    assert TokenEntry.objects.count() == ContractPayment.objects.count() == 1
    confirmed = event(failed, "payment_confirmed", 3)
    assert apply_delivery(confirmed) == "applied"
    sub.refresh_from_db()
    assert sub.status == "active" and sub.paid_term_start == start
    assert TokenEntry.objects.count() == ContractPayment.objects.count() == 2


def test_expired_first_payment_creates_no_access(sale):
    first, attempt, _ = sale()
    first["kind"] = "payment_expired"
    assert apply_delivery(first) == "applied"
    attempt.refresh_from_db()
    assert attempt.status == "expired"
    assert not Subscription.objects.exists() and not TokenEntry.objects.exists()
    assert not Contract.objects.exists()


def test_scheduled_cancellation_preserves_all_paid_windows(sale, monkeypatch):
    first, _, _ = sale("year")
    start = datetime.fromisoformat(first["term_start"])
    monkeypatch.setattr("django_core_micha.billing.installments.timezone.now", lambda: start)
    assert apply_delivery(first) == "applied"
    sub = Subscription.objects.get()
    period = (sub.paid_term_start, sub.paid_term_end, sub.current_period_start, sub.current_period_end)
    cancel = event(first, "cancellation_scheduled", 2)
    assert apply_delivery(cancel) == "applied"
    assert apply_delivery(cancel) == "duplicate"
    sub.refresh_from_db()
    assert sub.cancel_at_period_end and Contract.objects.get().status == "cancellation_scheduled"
    assert (sub.paid_term_start, sub.paid_term_end, sub.current_period_start, sub.current_period_end) == period
    for index in range(1, 12):
        issue_due_installments(sub, boundary(start, index))
    assert AnnualInstallment.objects.filter(status="granted").count() == 12
    assert PaymentDelivery.objects.count() == 2


def test_end_stops_future_windows_and_preserves_unrelated_credit(sale, monkeypatch):
    first, attempt, _ = sale("year")
    start = datetime.fromisoformat(first["term_start"])
    monkeypatch.setattr("django_core_micha.billing.installments.timezone.now", lambda: start)
    assert apply_delivery(first) == "applied"
    sub = Subscription.objects.get()
    credit_purchase(attempt.user, 100, reference="package")
    old = grant_tokens(attempt.user, 9, expires_at=boundary(start, 5), reference="other-grant", purpose="test")
    at = start + timedelta(days=10)
    ended = event(first, "entitlement_ended", 2, occurred_at=at.isoformat())
    assert apply_delivery(ended) == "applied"
    sub.refresh_from_db()
    assert sub.status == "canceled" and sub.ended_at == at
    assert Contract.objects.get().status == "ended"
    assert AnnualInstallment.objects.filter(status="ended").count() == 11
    assert AnnualInstallment.objects.get(index=0).grant.remaining == 0
    assert TokenEntry.objects.get(reference="package").remaining == 100
    old.refresh_from_db()
    assert old.remaining == 9
    assert issue_due_installments(sub, boundary(start, 2)) == []
    later = event(first, "payment_confirmed", 3)
    assert apply_delivery(later) == "rejected"
    assert PaymentDelivery.objects.get(delivery_id=later["delivery_id"]).reason == "contract_ended"
    sub.refresh_from_db()
    assert sub.status == "canceled"


def test_failed_delivery_is_held_until_confirmation(sale):
    first, _, _ = sale()
    failed = event(first, "payment_failed", 2)
    assert apply_delivery(failed) == "pending"
    assert not Subscription.objects.exists()
    assert apply_delivery(first) == "applied"
    assert list(PaymentDelivery.objects.order_by("sequence").values_list("status", flat=True)) == ["applied", "applied"]
    assert Subscription.objects.get().status == "past_due"
    assert TokenEntry.objects.count() == 1


def test_other_contract_does_not_affect_legacy_annual_grant(sale):
    first, attempt, _ = sale()
    start = datetime.fromisoformat(first["term_start"])
    legacy = Subscription.objects.create(user=attempt.user, plan_key="personal", status="active",
        stripe_subscription_id="legacy", current_period_start=start, current_period_end=boundary(start, 12))
    grant = grant_tokens(attempt.user, 360, expires_at=boundary(start, 12),
                         reference=f"stripe:legacy:{int(start.timestamp())}", purpose="test")
    assert apply_delivery(first) == "applied"
    assert apply_delivery(event(first, "entitlement_ended", 2)) == "applied"
    legacy.refresh_from_db()
    grant.refresh_from_db()
    assert legacy.status == "active" and grant.remaining == 360
    assert not AnnualInstallment.objects.filter(subscription=legacy).exists()
