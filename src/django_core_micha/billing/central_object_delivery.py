"""Apply verified central project payments under the object subject lock."""
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .contracts import create_contract_for_purchase
from .fulfilment_core import record_payment
from .models import Contract, ObjectSubscription, Purchase


def apply_object_payment(row, attempt, identity, plan):
    p = row.payload
    start, end, occurred = (parse_datetime(p[k]) for k in ("term_start", "term_end", "occurred_at"))
    ref = p["contract_ref"]
    # A second blocking contract for the subject is rejected as contract_binding by
    # _validate under the same subject lock; nothing here may raise inside the atomic block.
    purchase, _ = Purchase.objects.get_or_create(stripe_object_id=ref, defaults={
        "user": attempt.payer, "kind": "object_subscription", "plan_key": plan.key,
        "stripe_payment_intent_id": p["payment_ref"], "amount_paid_cents": identity.amount_minor,
        "currency": identity.currency, "purchased_at": occurred, "term_start": start, "term_end": end})
    contract, _ = create_contract_for_purchase(purchase, plan, published_price=identity)
    sub, _ = ObjectSubscription.objects.get_or_create(stripe_subscription_id=ref, defaults={
        "subject": attempt.subject, "payer": attempt.payer, "plan_key": plan.key, "status": "active",
        "current_period_start": start, "current_period_end": end, "blocks_purchase": True})
    if not sub.ended_at and (sub.current_period_end is None or end > sub.current_period_end):
        sub.status, sub.current_period_start, sub.current_period_end = "active", start, end
        sub.blocks_purchase = True
        sub.save(update_fields=("status", "current_period_start", "current_period_end", "blocks_purchase"))
    record_payment(contract, invoice_id="", payment_ref=p["payment_ref"], charge="",
        amount=identity.amount_minor, currency=identity.currency, paid_at=occurred,
        term_start=start, term_end=end, billing_reason="initial" if row.sequence == 1 else "renewal")
    attempt.status = "completed"
    attempt.save(update_fields=("status", "updated_at"))
    row.status, row.applied_at = "applied", timezone.now()
    row.save(update_fields=("status", "applied_at"))


def apply_object_lifecycle(row, attempt):
    sub = ObjectSubscription.objects.select_for_update().filter(
        subject=attempt.subject, stripe_subscription_id=row.contract_ref).first()
    contract = Contract.objects.select_for_update().filter(stripe_object_id=row.contract_ref).first()
    if row.kind in ("payment_failed", "payment_expired"):
        if sub and sub.status == "active" and not sub.ended_at:
            sub.status = "past_due"
            sub.save(update_fields=("status",))
        elif not sub and attempt.status not in ("paid", "completed"):
            attempt.status = "failed" if row.kind == "payment_failed" else "expired"
            attempt.save(update_fields=("status", "updated_at"))
    elif row.kind == "cancellation_scheduled" and sub and not sub.ended_at:
        sub.cancel_at_period_end = True
        sub.save(update_fields=("cancel_at_period_end",))
        if contract and contract.status not in ("ended", "withdrawn"):
            contract.status, contract.cancel_effective_at = "cancellation_scheduled", sub.current_period_end
            contract.save(update_fields=("status", "cancel_effective_at", "updated_at"))
    elif row.kind == "entitlement_ended" and sub:
        sub.status, sub.ended_at, sub.cancel_at_period_end = "canceled", parse_datetime(row.payload["occurred_at"]), False
        sub.blocks_purchase = False
        sub.save(update_fields=("status", "ended_at", "cancel_at_period_end", "blocks_purchase"))
        if contract and contract.status != "withdrawn":
            contract.status = "ended"
            contract.save(update_fields=("status", "updated_at"))
    row.status, row.applied_at = "applied", timezone.now()
    row.save(update_fields=("status", "applied_at"))
