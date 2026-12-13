from types import SimpleNamespace

import pytest
from django.db import transaction

from django_core_micha.billing import stripe_service
from django_core_micha.billing.installments import end_refunded_payment, issue_due_installments
from django_core_micha.billing.models import AnnualInstallment, Contract, ContractPayment, PublishedPriceIdentity, Refund, Subscription, TokenEntry
from django_core_micha.billing.services import credit_purchase
from django_core_micha.billing.tests.test_annual_installments import annual, dt, paid

pytestmark = pytest.mark.django_db


def contract_and_payment(annual, start, end, suffix):
    contract, _ = Contract.objects.get_or_create(user=annual[0], app="sample", kind="subscription",
        plan_key="personal", stripe_object_id="sub_annual", defaults={"published_price": PublishedPriceIdentity.objects.get()})
    invoice = {"id": "invoice_" + suffix, "payment_intent": "pi_" + suffix, "amount_paid": 12000,
        "currency": "chf", "lines": {"data": [{"period": {"start": int(start.timestamp()), "end": int(end.timestamp())}}]}}
    return contract, stripe_service._record_contract_payment(contract, invoice, "renewal")


@pytest.mark.parametrize("renewed", [False, True])
def test_full_refund_is_scoped_to_paid_term_and_replay(annual, monkeypatch, renewed):
    paid(annual)
    sub = Subscription.objects.get()
    _, first = contract_and_payment(annual, dt(2024, 1, 31), dt(2025, 1, 31), "first")
    purchase = credit_purchase(annual[0], 37, reference="separate-package")
    payment = first
    if renewed:
        sub.current_period_start, sub.current_period_end = dt(2025, 1, 31), dt(2026, 1, 31)
        sub.paid_term_start, sub.paid_term_end = sub.current_period_start, sub.current_period_end
        sub.save(update_fields=("current_period_start", "current_period_end", "paid_term_start", "paid_term_end"))
        issue_due_installments(sub, dt(2025, 1, 31))
        _, payment = contract_and_payment(annual, sub.current_period_start, sub.current_period_end, "renewal")
        first.refunded_cents = first.amount_paid_cents
        first.save(update_fields=("refunded_cents",))
        with transaction.atomic():
            end_refunded_payment(first, dt(2025, 2, 1))
        assert AnnualInstallment.objects.get(term_start=sub.current_period_start, index=0).grant.remaining == 20
    now = dt(2025, 2, 1) if renewed else dt(2024, 2, 1)
    payment.refunded_cents = 5000
    payment.save(update_fields=("refunded_cents",))
    with transaction.atomic():
        end_refunded_payment(payment, now)
    assert AnnualInstallment.objects.get(term_start=payment.term_start, index=0).grant.remaining == 20
    payment.refunded_cents = payment.amount_paid_cents
    payment.save(update_fields=("refunded_cents",))
    with transaction.atomic():
        end_refunded_payment(payment, now)
        end_refunded_payment(payment, now)
    rows = AnnualInstallment.objects.filter(term_start=payment.term_start)
    assert rows.filter(status="ended").count() == 11
    assert rows.get(index=0).grant.remaining == 0
    assert TokenEntry.objects.filter(kind="expiry").count() == 1
    purchase.refresh_from_db()
    assert purchase.remaining == 37
    if renewed:
        assert AnnualInstallment.objects.get(term_start=first.term_start, index=0).grant.amount == 20


def test_invoice_period_recording_is_immutable_on_replay(annual):
    paid(annual)
    contract, payment = contract_and_payment(annual, dt(2024, 1, 31), dt(2025, 1, 31), "recorded")
    replay = stripe_service._record_contract_payment(contract, {"id": payment.stripe_invoice_id,
        "period_start": int(dt(2025, 1, 31).timestamp()), "period_end": int(dt(2026, 1, 31).timestamp())}, "renewal")
    assert (replay.term_start, replay.term_end) == (dt(2024, 1, 31), dt(2025, 1, 31))


def test_confirmed_refund_webhook_replay_is_idempotent(annual):
    paid(annual)
    contract, payment = contract_and_payment(annual, dt(2024, 1, 31), dt(2025, 1, 31), "event")
    row = Refund.objects.create(contract=contract, payment=payment, amount_cents=12000, currency="chf",
        idempotency_key="dcm-refund:sample:event", due_by=dt(2024, 2, 1))
    data = {"id": "re_test", "status": "succeeded", "amount": 12000, "currency": "chf",
        "created": int(dt(2024, 2, 1).timestamp()), "payment_intent": payment.stripe_payment_intent_id,
        "metadata": {"app": "sample", "contract_id": str(contract.pk), "dcm_refund": row.idempotency_key}}
    with transaction.atomic():
        assert stripe_service.complete_contract_refund(data)
        assert stripe_service.complete_contract_refund(data)
    payment.refresh_from_db()
    assert payment.refunded_cents == 12000
    assert AnnualInstallment.objects.filter(status="ended").count() == 11
    assert TokenEntry.objects.filter(kind="expiry").count() == 1
