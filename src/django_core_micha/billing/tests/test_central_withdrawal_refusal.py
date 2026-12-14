from unittest.mock import Mock

import pytest

from django_core_micha.billing.central_withdrawal import flush_pending_withdrawals
from django_core_micha.billing.models import Contract, Declaration, TokenEntry
from django_core_micha.billing.tests.test_central_withdrawal import catalogue, prepare, sale
from django_core_micha.billing.withdrawal import withdraw


@pytest.mark.django_db
@pytest.mark.parametrize("unknown", [
    TimeoutError(), (503, {"code": "busy"}), (400, {}), (422, {"code": ["bad"]}),
    (409, {"code": "1bad"}), (409, {"code": "x" * 129}), (409, {"code": ""}), (409, []),
])
@pytest.mark.parametrize("final", [409, 429])
def test_retry_unknown_then_stop_on_refusal(unknown, final, sale, monkeypatch, django_capture_on_commit_callbacks):
    _, purchase, now = prepare(sale)
    entries = TokenEntry.objects.count()
    transport = Mock(side_effect=[unknown, (final, {"code": "amount_exceeds_refundable"})])
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", transport)
    with django_capture_on_commit_callbacks(execute=True):
        calculation, _ = withdraw(purchase, now)
    declaration = Declaration.objects.get()
    original = declaration.central_withdrawal
    assert original["state"] == "pending"
    flush_pending_withdrawals()
    flush_pending_withdrawals()
    assert withdraw(purchase, now) == (calculation, True)
    assert transport.call_count == 2
    assert transport.call_args_list[0] == transport.call_args_list[1]
    assert transport.call_args.args[1] == "/v1/withdrawals"
    assert transport.call_args.args[2]["idempotency_key"] == original["idempotency_key"]
    declaration.refresh_from_db()
    assert declaration.received_at == now
    assert declaration.central_withdrawal == {
        **original, "state": "refused", "code": "amount_exceeds_refundable",
    }
    purchase.refresh_from_db()
    assert purchase.status == Contract.objects.get().status == "active"
    assert TokenEntry.objects.count() == entries
