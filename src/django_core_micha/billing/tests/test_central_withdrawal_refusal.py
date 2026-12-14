from unittest.mock import Mock
import json

import pytest
from django.test import RequestFactory

from django_core_micha.billing.central_withdrawal import flush_pending_withdrawals
from django_core_micha.billing.central_payments import CentralRefused
from django_core_micha.billing.models import Contract, Declaration, TokenEntry
from django_core_micha.billing.tests.test_central_withdrawal import catalogue, prepare, sale
from django_core_micha.billing.withdrawal import withdraw
from django_core_micha.billing.views import contract_withdraw, withdrawal_execute
from django_core_micha.billing.contracts import contract_summary


@pytest.mark.django_db
@pytest.mark.parametrize("unknown", [
    TimeoutError(), (503, {"code": "busy"}), (400, {}), (422, {"code": ["bad"]}),
    (409, {"code": "1bad"}), (409, {"code": "x" * 129}), (409, {"code": ""}), (409, []),
    *[(status, {"code": "busy"}) for status in (400, 401, 403, 408, 429)],
    *[CentralRefused("busy", status) for status in (400, 401, 403, 408, 429)], CentralRefused("", 422),
])
@pytest.mark.parametrize("final", [409, 422])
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
        "refusal_history": [{"code": "amount_exceeds_refundable", "idempotency_key": original["idempotency_key"], "calculation": original["calculation"]}],
    }
    purchase.refresh_from_db()
    assert purchase.status == Contract.objects.get().status == "active"
    assert TokenEntry.objects.count() == entries


@pytest.mark.django_db
@pytest.mark.parametrize("status", [409, 422])
def test_raised_refusal_and_user_responses(status, sale, monkeypatch, django_capture_on_commit_callbacks):
    _, purchase, now = prepare(sale)
    transport = Mock(side_effect=CentralRefused("amount_refused", status))
    monkeypatch.setattr("django_core_micha.billing.central_payments._transport", transport)
    monkeypatch.setattr("django_core_micha.billing.views._contract_config_enabled", lambda: True)
    with django_capture_on_commit_callbacks(execute=True):
        withdraw(purchase, now)
    contract = Contract.objects.get()
    request = RequestFactory().post("/", data=json.dumps({"confirm": True}), content_type="application/json")
    request.user = purchase.user
    for response in (withdrawal_execute(request, purchase.pk), contract_withdraw(request, contract.reference)):
        data = json.loads(response.content)
        assert data["status"] == "refused" and data["code"] == "amount_refused"
        assert not data.get("already_withdrawn", False) and data.get("withdrawn_at") is None
    assert contract_summary(contract)["declarations"][0]["status"] == "refused"
    assert contract_summary(contract)["declarations"][0]["code"] == "amount_refused"
    assert Declaration.objects.count() == 1 and transport.call_count == 1
