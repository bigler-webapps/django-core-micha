"""Durable central withdrawal requests and retry of uncertain executions."""
from dataclasses import asdict
import secrets
import re

from django.db import transaction
from django.utils import timezone

from .central_payments import CentralPaymentClient, CentralRefused, CentralUnavailable
from .models import Contract, Declaration, Purchase
from .withdrawal import RefundCalculation, _owner_accounts, eligibility, refund_amount


def _calculation(contract, now):
    purchase = contract.purchase
    if contract.kind == "object_subscription":
        from .object_withdrawal import object_withdrawal_preview
        return object_withdrawal_preview(contract, now)
    if not purchase:
        raise ValueError("payment_reference_missing")
    if contract.withdrawal_policy == "full":
        amount = sum(max(0, p.amount_paid_cents - p.refunded_cents) for p in contract.payments.all())
        return {"time_share_cents": 0, "token_share_cents": 0, "used_cents": purchase.amount_paid_cents - amount,
                "refund_cents": amount, "currency": purchase.currency}
    list(_owner_accounts(purchase).select_for_update().values_list("pk", flat=True))
    return {**asdict(refund_amount(purchase, now)), "currency": purchase.currency}


def request_declaration_withdrawal(declaration, *, operator_accepted=False):
    with transaction.atomic():
        contract = Contract.objects.select_for_update(of=("self",)).select_related("purchase").get(pk=declaration.contract_id)
        prior = Declaration.objects.filter(contract=contract, kind="withdrawal").exclude(central_withdrawal={}).order_by("pk").first()
        if prior:
            return prior
        declaration = Declaration.objects.select_for_update().get(pk=declaration.pk)
        if contract.withdrawal_policy == "full" or contract.kind == "object_subscription":
            from .contracts import withdrawal_eligibility
            eligible = withdrawal_eligibility(contract, declaration.received_at)
        else:
            eligible = eligibility(contract.purchase, declaration.received_at)
        if not eligible.eligible and not operator_accepted:
            raise ValueError(eligible.reason)
        calculation = _calculation(contract, declaration.received_at)
        declaration.central_withdrawal = {"state": "pending", "calculation": calculation,
            "idempotency_key": f"dcm-withdrawal:{contract.app}:{declaration.reference}"}
        declaration.status = "accepted"
        declaration.save(update_fields=("central_withdrawal", "status"))
        transaction.on_commit(lambda pk=declaration.pk: execute_pending(pk))
        return declaration


def request_purchase_withdrawal(purchase, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        contract = Contract.objects.select_for_update().get(purchase=purchase, published_price__isnull=False)
        prior = Declaration.objects.filter(contract=contract, kind="withdrawal").exclude(central_withdrawal={}).order_by("pk").first()
        if prior:
            data = prior.central_withdrawal["calculation"]
            return RefundCalculation(*(data[k] for k in ("time_share_cents", "token_share_cents", "used_cents", "refund_cents"))), True
        declaration = Declaration.objects.create(app=contract.app, kind="withdrawal", channel="account",
            contract=contract, user=contract.user, received_at=now)
        declaration = request_declaration_withdrawal(declaration)
        data = declaration.central_withdrawal["calculation"]
        return RefundCalculation(*(data[k] for k in ("time_share_cents", "token_share_cents", "used_cents", "refund_cents"))), False


def execute_pending(pk):
    # The row lock serializes competing flushes; an uncertain call retains its key and body.
    with transaction.atomic():
        declaration = Declaration.objects.select_for_update(of=("self",)).select_related("contract").get(pk=pk)
        data = declaration.central_withdrawal
        if data.get("state") != "pending":
            return
        try:
            CentralPaymentClient(declaration.app).withdraw(declaration.contract.stripe_object_id,
                data["calculation"], data["idempotency_key"])
        except CentralUnavailable:
            return
        except CentralRefused as exc:
            if exc.status not in (409, 422) or not isinstance(exc.code, str):
                return
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,127}", exc.code):
                return
            history = data.get("refusal_history", []) + [{"code": exc.code, "idempotency_key": data["idempotency_key"], "calculation": data["calculation"]}]
            declaration.central_withdrawal = {**data, "state": "refused", "code": exc.code, "refusal_history": history}
        else:
            declaration.central_withdrawal = {**data, "state": "requested"}
        declaration.save(update_fields=("central_withdrawal",))


def resubmit_refused(reference, calculation):
    """Record an operator-corrected calculation before sending it to BCO."""
    from django.conf import settings
    with transaction.atomic():
        declaration = Declaration.objects.select_for_update(of=("self",)).select_related("contract__purchase").get(
            reference=reference, app=getattr(settings, "DCM_BILLING_APP", ""), kind="withdrawal")
        data = declaration.central_withdrawal
        if data.get("state") != "refused":
            raise ValueError("withdrawal_not_refused")
        original = data.get("original_calculation", data["calculation"])
        if (not isinstance(calculation, dict) or set(calculation) != set(original)
                or calculation.get("currency") != original.get("currency")
                or any(type(calculation[k]) is not int or calculation[k] < 0 for k in calculation if k != "currency")):
            raise ValueError("invalid_calculation")
        if "amount_paid_cents" in calculation:
            valid = (calculation["amount_paid_cents"] == original["amount_paid_cents"]
                     and calculation["refunded_cents"] == original["refunded_cents"]
                     and calculation["refund_cents"] <= calculation["amount_paid_cents"] - calculation["refunded_cents"])
        else:
            paid = declaration.contract.purchase.amount_paid_cents
            valid = (calculation["used_cents"] + calculation["refund_cents"] == paid
                     and calculation["time_share_cents"] <= paid and calculation["token_share_cents"] <= paid
                     and calculation["used_cents"] >= max(calculation["time_share_cents"], calculation["token_share_cents"]))
        if not valid:
            raise ValueError("invalid_calculation")
        declaration.central_withdrawal = {**data, "state": "pending", "original_calculation": original,
            "calculation": calculation, "idempotency_key": f"dcm-withdrawal:{declaration.app}:{declaration.reference}:{secrets.token_hex(16)}"}
        declaration.central_withdrawal.pop("code", None)
        declaration.save(update_fields=("central_withdrawal",))
        transaction.on_commit(lambda pk=declaration.pk: execute_pending(pk))


def flush_pending_withdrawals():
    from django.conf import settings
    ids = Declaration.objects.filter(app=getattr(settings, "DCM_BILLING_APP", ""),
        kind="withdrawal", central_withdrawal__state="pending").values_list("pk", flat=True)
    for pk in list(ids):
        execute_pending(pk)
