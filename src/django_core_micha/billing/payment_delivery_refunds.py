"""Local effects of confirmed central refunds and withdrawals."""
from django.db.models import Q
from django.utils.dateparse import parse_datetime

from .contracts import _owner_accounts, _refund_row
from .installments import end_refunded_payment
from .models import AnnualInstallment, Contract, ContractPayment, Declaration, PaymentDelivery, Refund, TokenEntry, Subscription, ObjectSubscription, TeamPackage
from .withdrawal import complete_withdrawal


def _reverse_payment_grants(payment):
    contract = payment.contract
    purchase = contract.purchase
    refs = []
    if contract.kind == "subscription" and payment.term_start:
        refs.append(f"stripe:{contract.stripe_object_id}:{int(payment.term_start.timestamp())}")
        refs.extend(AnnualInstallment.objects.filter(
            subscription__stripe_subscription_id=contract.stripe_object_id,
            term_start=payment.term_start, grant__isnull=False,
        ).values_list("grant__reference", flat=True))
    elif contract.kind == "team_package" and TeamPackage.objects.filter(
            stripe_ref=contract.stripe_object_id, purchase_attempt__isnull=False).exists():
        from .team_billing import term_reference
        refs.append(term_reference(contract.stripe_object_id, payment.term_start))
    elif purchase:
        refs.extend(purchase.grant_references or [])
    if contract.kind == "team_package":
        # Match the package-before-account order used by reservations.
        TeamPackage.objects.select_for_update().filter(stripe_ref=contract.stripe_object_id).first()
    list(_owner_accounts(contract).select_for_update().values_list("pk", flat=True))
    for entry in TokenEntry.objects.select_for_update().filter(
            account__in=_owner_accounts(contract), kind__in=("grant", "purchase"),
            reference__in=refs, remaining__gt=0):
        left = int(entry.remaining)
        entry.remaining = 0
        entry.save(update_fields=("remaining",))
        TokenEntry.objects.get_or_create(account=entry.account, kind="expiry",
            reference=f"refund:{payment.pk}:{entry.pk}",
            defaults={"amount": -left, "purpose": "refund", "app": contract.app})


def apply_confirmed_refund(delivery):
    payload = delivery.payload
    contract = Contract.objects.select_for_update().filter(
        stripe_object_id=delivery.contract_ref).first()
    payments = ContractPayment.objects.select_for_update().filter(
        contract=contract, stripe_payment_intent_id=payload["payment_ref"]) if contract else ContractPayment.objects.none()
    if payments.count() != 1:
        return "payment_binding"
    payment = payments.get()
    if not PaymentDelivery.objects.filter(contract_ref=delivery.contract_ref,
            purchase_ref=delivery.purchase_ref, kind="payment_confirmed", status="applied",
            payload__payment_ref=payload["payment_ref"]).exists():
        return "payment_binding"
    if payload.get("currency") != payment.currency:
        return "refund_currency_mismatch"
    amount = payload.get("refund_minor")
    if type(amount) is not int or amount < 0 or (amount == 0 and delivery.kind != "withdrawal_confirmed") or amount > payment.amount_paid_cents - payment.refunded_cents:
        return "refund_exceeds_payment"
    if (payment.term_start != parse_datetime(payload["term_start"]) or
            payment.term_end != parse_datetime(payload["term_end"])):
        return "payment_binding"
    team_term = None
    if contract.kind == "team_subscription":
        from .team_reversals import locked_payment_term
        team_term = locked_payment_term(payment)
        if not team_term:
            return "payment_binding"
    if delivery.kind == "withdrawal_confirmed" and not contract.purchase_id:
        return "payment_binding"
    pending = Refund.objects.select_for_update().filter(payment=payment,
        status__in=("pending", "requested", "requires_action")).first()
    if pending and (pending.amount_cents != amount or pending.currency != payment.currency):
        return "refund_conflict"
    occurred = parse_datetime(payload["occurred_at"])
    declaration = Declaration.objects.select_for_update().filter(contract=contract, kind="withdrawal", central_withdrawal__state__in=("pending", "requested", "refused")).first()
    data = declaration.central_withdrawal if declaration else {}
    requests = [{"idempotency_key": data.get("idempotency_key"), "calculation": data.get("calculation", {})}] + data.get("refusal_history", [])
    withdrawal_ref = payload.get("withdrawal_ref")
    matches = declaration and (delivery.kind == "withdrawal_confirmed" or (
        isinstance(withdrawal_ref, str) and bool(withdrawal_ref)
        and contract.purchase_id and payment.stripe_payment_intent_id == contract.purchase.stripe_payment_intent_id
        and any(r.get("idempotency_key") == withdrawal_ref and r.get("calculation", {}).get("refund_cents") == amount
                and r.get("calculation", {}).get("currency") == payment.currency for r in requests)))
    if pending:
        refund = pending
    elif amount:
        if not matches:
            declaration = Declaration.objects.create(app=contract.app, kind="withdrawal", channel="operator",
                contract=contract, user=contract.user, status="effective", effective_at=occurred)
        refund = _refund_row(declaration, payment, payment.refunded_cents, amount)
    else:
        refund = None
    if refund:
        refund.status = "succeeded"
        refund.stripe_refund_id = payload.get("refund_id") or refund.stripe_refund_id
        refund.last_error_code = ""
        refund.save(update_fields=("status", "stripe_refund_id", "last_error_code", "updated_at"))
    payment.refunded_cents += amount
    payment.save(update_fields=("refunded_cents",))
    if matches:
        declaration.central_withdrawal = {**declaration.central_withdrawal, "state": "confirmed"}
        declaration.status = "effective"
        declaration.effective_at = occurred
        declaration.save(update_fields=("central_withdrawal", "status", "effective_at"))
    is_withdrawal = delivery.kind == "withdrawal_confirmed" or matches
    if is_withdrawal and not team_term:
        complete_withdrawal(contract.purchase_id, now=occurred, refund_cents=amount,
            refund_id=payload.get("refund_id") or "", provider_cancel=False)
        contract.status = "withdrawn"
        contract.save(update_fields=("status", "updated_at"))
    if is_withdrawal or payment.refunded_cents >= payment.amount_paid_cents:
        if team_term:
            from .team_reversals import reverse_team_term
            later = reverse_team_term(team_term, payment, occurred)
            if not later and contract.status not in ("ended", "withdrawn"):
                contract.status = "withdrawn" if is_withdrawal else "ended"
                contract.save(update_fields=("status", "updated_at"))
            return ""
        _reverse_payment_grants(payment)
        end_refunded_payment(payment, occurred)
        if not is_withdrawal and payment.refunded_cents >= payment.amount_paid_cents:
            later_term_paid = ContractPayment.objects.filter(contract=contract, term_end__gt=payment.term_end).exists()
            if contract.kind in ("subscription", "object_subscription") and not later_term_paid:
                model = Subscription if contract.kind == "subscription" else ObjectSubscription
                sub = model.objects.select_for_update().filter(stripe_subscription_id=contract.stripe_object_id).first()
                if sub and not sub.ended_at:
                    sub.status, sub.ended_at, sub.cancel_at_period_end = "canceled", occurred, False
                    fields = ["status", "ended_at", "cancel_at_period_end"]
                    if contract.kind == "object_subscription":
                        sub.blocks_purchase = False
                        fields.append("blocks_purchase")
                    sub.save(update_fields=fields)
                if contract.status not in ("ended", "withdrawn"):
                    contract.status = "ended"
                    contract.save(update_fields=("status", "updated_at"))
            elif contract.kind == "team_package" and not later_term_paid:
                TeamPackage.objects.filter(stripe_ref=contract.stripe_object_id).filter(
                    Q(ends_at__isnull=True) | Q(ends_at__gt=occurred)).update(ends_at=occurred)
                if contract.status not in ("ended", "withdrawn"):
                    contract.status = "ended"
                    contract.save(update_fields=("status", "updated_at"))
    return ""
