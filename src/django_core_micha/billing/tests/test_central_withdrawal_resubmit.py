from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from django_core_micha.billing.central_withdrawal import flush_pending_withdrawals
from django_core_micha.billing.declarations import create_owner_declaration
from django_core_micha.billing.models import Contract, Declaration
from django_core_micha.billing.payment_delivery import apply_delivery
from django_core_micha.billing.tests.test_central_withdrawal import catalogue, prepare, sale
from django_core_micha.billing.tests.test_payment_delivery_refunds import confirmed
from django_core_micha.billing.withdrawal import withdraw

pytestmark = pytest.mark.django_db


def test_resubmit_preserves_declaration_and_uses_new_key(sale, monkeypatch, django_capture_on_commit_callbacks):
    _, purchase, now = prepare(sale)
    transport = Mock(side_effect=[(409, {"code": "amount_exceeds_refundable"}), TimeoutError(), (200, {})])
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", transport)
    with django_capture_on_commit_callbacks(execute=True):
        withdraw(purchase, now)
    declaration = Declaration.objects.get()
    original = declaration.central_withdrawal
    # A refused declaration is no longer the prior request (a new request is possible, see
    # test_withdrawal_token_hold.py), so the operator resubmission is exercised before any new request.
    assert declaration.status == "rejected" and Declaration.objects.count() == 1
    corrected = {**original["calculation"], "refund_cents": 1,
                 "used_cents": purchase.amount_paid_cents - 1}
    import json
    with django_capture_on_commit_callbacks(execute=True):
        call_command("billing_resubmit_withdrawal", "--", declaration.reference, json.dumps(corrected))
    declaration.refresh_from_db()
    data = declaration.central_withdrawal
    assert declaration.received_at == now
    assert data["original_calculation"] == original["calculation"]
    assert data["calculation"] == corrected
    assert data["refusal_history"] == original["refusal_history"]
    assert data["idempotency_key"] != original["idempotency_key"]
    assert data["state"] == "pending" and declaration.status == "accepted"
    assert transport.call_args_list[1].args[2]["calculation"] == corrected
    assert transport.call_args_list[1].args[2]["idempotency_key"] == data["idempotency_key"]
    flush_pending_withdrawals()
    assert transport.call_args_list[1] == transport.call_args_list[2]
    declaration.refresh_from_db()
    assert declaration.central_withdrawal["state"] == "requested"
    with pytest.raises(CommandError, match="withdrawal_not_refused"):
        call_command("billing_resubmit_withdrawal", "--", declaration.reference, json.dumps(corrected))


@pytest.mark.parametrize("resubmit", [False, True])
@pytest.mark.parametrize("kind", ["withdrawal_confirmed", "refund_confirmed"])
def test_confirmation_stops_resending(sale, monkeypatch, django_capture_on_commit_callbacks, resubmit, kind):
    payload, purchase, now = prepare(sale)
    transport = Mock(side_effect=[(422, {"code": "refused"}), TimeoutError()])
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", transport)
    with django_capture_on_commit_callbacks(execute=True):
        calc, _ = withdraw(purchase, now)
    declaration = Declaration.objects.get()
    if resubmit:
        import json
        with django_capture_on_commit_callbacks(execute=True):
            call_command("billing_resubmit_withdrawal", "--", declaration.reference, json.dumps(declaration.central_withdrawal["calculation"]))
    delivery = confirmed(payload, calc.refund_cents, kind=kind)
    if kind == "refund_confirmed":
        declaration.refresh_from_db()
        delivery["withdrawal_ref"] = declaration.central_withdrawal["idempotency_key"]
    assert apply_delivery(delivery) == "applied"
    assert apply_delivery(delivery) == "duplicate"
    declaration.refresh_from_db()
    assert declaration.central_withdrawal["state"] == "confirmed"
    purchase.refresh_from_db()
    assert purchase.withdrawn_at is not None
    calls = transport.call_count
    flush_pending_withdrawals()
    assert transport.call_count == calls


def test_refund_requires_reference_and_matches_earlier_calculation(sale, monkeypatch, django_capture_on_commit_callbacks):
    import json
    payload, purchase, now = prepare(sale)
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", Mock(side_effect=[(409, {"code": "refused"}), TimeoutError()]))
    with django_capture_on_commit_callbacks(execute=True):
        calc, _ = withdraw(purchase, now)
    declaration = Declaration.objects.get()
    key = declaration.central_withdrawal["idempotency_key"]
    corrected = {**declaration.central_withdrawal["calculation"], "refund_cents": 1, "used_cents": purchase.amount_paid_cents - 1}
    with django_capture_on_commit_callbacks(execute=True):
        call_command("billing_resubmit_withdrawal", "--", declaration.reference, json.dumps(corrected))
    unrelated = confirmed(payload, 1, seq=2)
    assert apply_delivery(unrelated) == "applied"
    declaration.refresh_from_db()
    assert declaration.central_withdrawal["state"] == "pending"
    delivery = confirmed(payload, calc.refund_cents, seq=3)
    delivery["withdrawal_ref"] = key
    assert apply_delivery(delivery) == "applied"
    declaration.refresh_from_db()
    assert declaration.central_withdrawal["state"] == "confirmed"


def test_reference_on_another_paid_term_does_not_confirm(sale, monkeypatch, django_capture_on_commit_callbacks):
    payload, purchase, now = prepare(sale)
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", Mock(return_value=(409, {"code": "refused"})))
    with django_capture_on_commit_callbacks(execute=True):
        calc, _ = withdraw(purchase, now)
    declaration = Declaration.objects.get()
    renewal = {**payload, "delivery_id": "renewal", "sequence": 2, "payment_ref": "renewal-payment",
               "term_start": payload["term_end"], "term_end": "2026-03-01T00:00:00+00:00"}
    assert apply_delivery(renewal) == "applied"
    refund = confirmed(renewal, calc.refund_cents, seq=3)
    refund["withdrawal_ref"] = declaration.central_withdrawal["idempotency_key"]
    assert apply_delivery(refund) == "applied"
    declaration.refresh_from_db()
    assert declaration.central_withdrawal["state"] == "refused"


@pytest.mark.parametrize("change", [{"refund_cents": -1}, {"refund_cents": True}, {"refund_cents": 999999}, {"currency": "usd"}, {"used_cents": 0}, {"extra": 1}])
def test_invalid_correction_is_not_sent(sale, monkeypatch, django_capture_on_commit_callbacks, change):
    import json
    _, purchase, now = prepare(sale)
    transport = Mock(return_value=(409, {"code": "refused"}))
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", transport)
    with django_capture_on_commit_callbacks(execute=True):
        withdraw(purchase, now)
    declaration = Declaration.objects.get()
    before = declaration.central_withdrawal
    with pytest.raises(CommandError, match="invalid_calculation"):
        call_command("billing_resubmit_withdrawal", "--", declaration.reference, json.dumps({**before["calculation"], **change}))
    declaration.refresh_from_db()
    assert declaration.central_withdrawal == before and transport.call_count == 1
