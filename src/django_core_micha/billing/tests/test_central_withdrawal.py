from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from django_core_micha.billing.central_payments import CentralUnavailable
from django_core_micha.billing.central_sync import pull_and_apply
from django_core_micha.billing.contracts import apply_extraordinary_termination
from django_core_micha.billing.models import AnnualInstallment, Contract, Declaration, Purchase, Refund, Subscription
from django_core_micha.billing.payment_delivery import apply_delivery
from django_core_micha.billing.tests.central_fakes import catalogue
from django_core_micha.billing.tests.test_payment_delivery import sale
from django_core_micha.billing.tests.test_payment_delivery_refunds import confirmed, eur_sale
from django_core_micha.billing.withdrawal import refund_amount, withdraw

pytestmark = pytest.mark.django_db


def prepare(sale, term="month"):
    payload, _, _ = sale(term)
    assert apply_delivery(payload) == "applied"
    purchase = Purchase.objects.get()
    purchase.billing_country = "DE"
    purchase.save(update_fields=("billing_country",))
    return payload, purchase, datetime.fromisoformat(payload["term_start"]) + timedelta(days=2)


def test_unknown_outcome_retries_same_request_and_double_click(sale, monkeypatch, django_capture_on_commit_callbacks):
    payload, purchase, now = prepare(sale)
    expected = refund_amount(purchase, now)
    call = Mock(side_effect=[CentralUnavailable(), {}])
    monkeypatch.setattr("django_core_micha.billing.central_payments.CentralPaymentClient.withdraw", call)
    with django_capture_on_commit_callbacks(execute=True):
        calc, duplicate = withdraw(purchase, now)
    assert calc == expected and not duplicate
    declaration = Declaration.objects.get(kind="withdrawal")
    assert declaration.central_withdrawal["state"] == "pending"
    assert withdraw(purchase, now + timedelta(days=30)) == (expected, True)
    pull_and_apply()
    declaration.refresh_from_db()
    assert declaration.central_withdrawal["state"] == "requested"
    assert call.call_count == 2 and call.call_args_list[0] == call.call_args_list[1]
    pull_and_apply()
    assert call.call_count == 2
    assert purchase.status == "active" and Contract.objects.get().status == "active"


def test_outage_then_delivery_completes_eur(sale, monkeypatch, django_capture_on_commit_callbacks):
    payload = eur_sale(sale)
    assert apply_delivery(payload) == "applied"
    purchase = Purchase.objects.get()
    purchase.billing_country = "DE"
    purchase.save(update_fields=("billing_country",))
    now = datetime.fromisoformat(payload["term_start"]) + timedelta(days=1)
    call = Mock(side_effect=[CentralUnavailable(), {}])
    monkeypatch.setattr("django_core_micha.billing.central_payments.CentralPaymentClient.withdraw", call)
    with django_capture_on_commit_callbacks(execute=True):
        calc, _ = withdraw(purchase, now)
    pull_and_apply()
    delivery = confirmed(payload, calc.refund_cents, kind="withdrawal_confirmed")
    assert apply_delivery(delivery) == "applied"
    assert apply_delivery(delivery) == "duplicate"
    purchase.refresh_from_db()
    assert purchase.status == "withdrawn" and purchase.currency == "eur"
    assert Refund.objects.get().currency == "eur"
    assert Declaration.objects.get().central_withdrawal["state"] == "confirmed"
    pull_and_apply()
    assert call.call_count == 2


def test_annual_withdrawal_ends_installments(sale, monkeypatch, django_capture_on_commit_callbacks):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr("django_core_micha.billing.installments.timezone.now", lambda: start)
    payload, purchase, now = prepare(sale, "year")
    with django_capture_on_commit_callbacks(execute=True):
        calc, _ = withdraw(purchase, now)
    assert apply_delivery(confirmed(payload, calc.refund_cents, kind="withdrawal_confirmed")) == "applied"
    assert Subscription.objects.get().status == "canceled"
    assert AnnualInstallment.objects.filter(status="ended").count() == 11


def test_extraordinary_termination_refused(sale):
    _, purchase, _ = prepare(sale)
    contract = Contract.objects.get(purchase=purchase)
    declaration = Declaration.objects.create(app=contract.app, contract=contract, user=contract.user,
        kind="cancellation", channel="operator", cancellation_type="extraordinary")
    with pytest.raises(ValueError, match="central_contract_requires_bco"):
        apply_extraordinary_termination(declaration)


def test_legacy_withdrawal_uses_stripe(monkeypatch, django_user_model):
    user = django_user_model.objects.create_user(username="legacy")
    now = datetime.now(timezone.utc)
    purchase = Purchase.objects.create(user=user, kind="token_package", plan_key="old", stripe_object_id="old",
        stripe_payment_intent_id="pi-old", amount_paid_cents=100, currency="eur", billing_country="DE", purchased_at=now)
    create = Mock(return_value={"id": "refund-old"})
    monkeypatch.setattr("django_core_micha.billing.stripe_service._stripe", lambda: SimpleNamespace(Refund=SimpleNamespace(create=create)))
    calc, already = withdraw(purchase, now)
    assert calc.refund_cents == 100 and not already
    create.assert_called_once()


def test_legacy_extraordinary_termination_uses_stripe(monkeypatch, django_user_model):
    user = django_user_model.objects.create_user(username="legacy-termination")
    now = datetime.now(timezone.utc)
    sub = Subscription.objects.create(user=user, plan_key="old", stripe_subscription_id="legacy-sub",
        status="active", current_period_end=now + timedelta(days=30))
    contract = Contract.objects.create(user=user, app="sample", kind="subscription", plan_key="old",
        stripe_object_id=sub.stripe_subscription_id)
    declaration = Declaration.objects.create(app="sample", contract=contract, user=user,
        kind="cancellation", channel="operator", cancellation_type="extraordinary")
    cancel = Mock()
    monkeypatch.setattr("django_core_micha.billing.stripe_service._stripe", lambda: SimpleNamespace(Subscription=SimpleNamespace(cancel=cancel)))
    apply_extraordinary_termination(declaration)
    cancel.assert_called_once_with("legacy-sub")
