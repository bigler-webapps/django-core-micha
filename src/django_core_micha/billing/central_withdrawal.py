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


def refused_withdrawal_pks(contract):
    """A declaration whose central withdrawal was refused is no longer a prior request (null-safe subquery)."""
    return Declaration.objects.filter(contract=contract, kind="withdrawal", central_withdrawal__state="refused").values("pk")


def prior_withdrawal_request(contract):
    """The contract's earliest withdrawal declaration that carries a central request and was not refused."""
    return Declaration.objects.filter(contract=contract, kind="withdrawal").exclude(central_withdrawal={}).exclude(
        pk__in=refused_withdrawal_pks(contract)).order_by("pk").first()


def request_declaration_withdrawal(declaration, *, operator_accepted=False):
    from .payment_delivery_refunds import hold_withdrawal_tokens, lock_withdrawal_owner
    with transaction.atomic():
        contract = Contract.objects.select_for_update(of=("self",)).select_related("purchase").get(pk=declaration.contract_id)
        prior = prior_withdrawal_request(contract)
        if prior:
            return prior
        declaration = Declaration.objects.select_for_update().get(pk=declaration.pk)
        if declaration.central_withdrawal:
            # Already carries a request (for example a refused one): never overwrite its data or reuse its key.
            return declaration
        if contract.withdrawal_policy == "full" or contract.kind == "object_subscription":
            from .contracts import withdrawal_eligibility
            eligible = withdrawal_eligibility(contract, declaration.received_at)
        else:
            eligible = eligibility(contract.purchase, declaration.received_at)
        if not eligible.eligible and not operator_accepted:
            raise ValueError(eligible.reason)
        if contract.withdrawal_policy != "full" and contract.kind != "object_subscription":
            # Same order as the hold below: package, then accounts, then entries.
            lock_withdrawal_owner(contract)
        calculation = _calculation(contract, declaration.received_at)
        declaration.central_withdrawal = {"state": "pending", "calculation": calculation,
            "idempotency_key": f"dcm-withdrawal:{contract.app}:{declaration.reference}"}
        declaration.status = "accepted"
        declaration.save(update_fields=("central_withdrawal", "status"))
        # After the calculation: held tokens would count as consumed. The refund amount and the held tokens match.
        hold_withdrawal_tokens(declaration, contract)
        transaction.on_commit(lambda pk=declaration.pk: execute_pending(pk))
        return declaration


def request_purchase_withdrawal(purchase, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        contract = Contract.objects.select_for_update().get(purchase=purchase, published_price__isnull=False)
        prior = prior_withdrawal_request(contract)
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
    from .payment_delivery_refunds import release_withdrawal_tokens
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
            # The request ends without a refund: the declaration is no longer accepted and the tokens are usable again.
            declaration.status = "rejected"
            release_withdrawal_tokens(declaration, declaration.contract)
        else:
            declaration.central_withdrawal = {**data, "state": "requested"}
        declaration.save(update_fields=("central_withdrawal", "status"))


def resubmit_refused(reference, calculation):
    """Record an operator-corrected calculation before sending it to BCO."""
    from django.conf import settings
    from .payment_delivery_refunds import hold_withdrawal_tokens, latest_hold_total
    app = getattr(settings, "DCM_BILLING_APP", "")
    with transaction.atomic():
        # Contract before declaration, as in the request path.
        contract_id = Declaration.objects.filter(reference=reference, app=app, kind="withdrawal").values_list("contract_id", flat=True).first()
        if contract_id:
            Contract.objects.select_for_update(of=("self",)).filter(pk=contract_id).first()
        declaration = Declaration.objects.select_for_update(of=("self",)).select_related("contract__purchase").get(
            reference=reference, app=app, kind="withdrawal")
        data = declaration.central_withdrawal
        if data.get("state") != "refused":
            raise ValueError("withdrawal_not_refused")
        if Declaration.objects.filter(contract_id=declaration.contract_id, kind="withdrawal",
                central_withdrawal__state__in=("pending", "requested", "confirmed")).exclude(pk=declaration.pk).exists():
            # A refusal allows a new request; two open requests would refund twice.
            raise ValueError("withdrawal_already_requested")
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
        previously_held = latest_hold_total(declaration.pk)
        declaration.central_withdrawal = {**data, "state": "pending", "original_calculation": original,
            "calculation": calculation, "idempotency_key": f"dcm-withdrawal:{declaration.app}:{declaration.reference}:{secrets.token_hex(16)}"}
        declaration.central_withdrawal.pop("code", None)
        declaration.status = "accepted"
        declaration.save(update_fields=("central_withdrawal", "status"))
        # The refusal released the tokens; the re-sent request takes them out of use again (new hold generation).
        if hold_withdrawal_tokens(declaration, declaration.contract) != previously_held:
            # Released tokens were spent meanwhile; the corrected calculation assumed them. The raise rolls back.
            raise ValueError("held_tokens_changed")
        transaction.on_commit(lambda pk=declaration.pk: execute_pending(pk))


def flush_pending_withdrawals():
    from django.conf import settings
    ids = Declaration.objects.filter(app=getattr(settings, "DCM_BILLING_APP", ""),
        kind="withdrawal", central_withdrawal__state="pending").values_list("pk", flat=True)
    for pk in list(ids):
        execute_pending(pk)
