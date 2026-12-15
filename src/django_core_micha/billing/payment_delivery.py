"""Validate and apply centrally delivered payment effects."""
import hashlib

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import models, transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .contracts import create_contract_for_purchase
from .fulfilment_core import fulfil_team_package, grant_period, record_payment
from .installment_schedule import boundary, windows
from .installments import end_installments, issue_due_installments
from .models import (CheckoutAttempt, ObjectCheckoutAttempt, ObjectBillingSubject, ObjectSubscription, Contract, ContractPayment, PaymentDelivery, PublishedPriceIdentity,
                     Purchase, Subscription)
from .published_fulfilment import PublishedFulfilmentError, resolve_published_sale
from .services import credit_purchase


def _validate(payload, *, pending=None):
    restore = False
    if type(payload.get("version")) is not int or payload["version"] != 1:
        return "version", None, None, None
    app = getattr(settings, "DCM_BILLING_APP", "")
    if payload.get("app") != app:
        return "app", None, None, None
    if payload.get("environment") != getattr(settings, "BCO_PAYMENTS_ENVIRONMENT", None):
        return "environment", None, None, None
    attempt = CheckoutAttempt.objects.select_related("user").filter(
        reference=payload.get("purchase_ref"), app=app).first()
    if not attempt:
        attempt = ObjectCheckoutAttempt.objects.select_related("payer", "subject").filter(
            reference=payload.get("purchase_ref"), subject__app=app).first()
    if not attempt:
        return "purchase", None, None, None
    is_object = isinstance(attempt, ObjectCheckoutAttempt)
    payer_id = attempt.payer_id if is_object else attempt.user_id
    if str(payload.get("payer_ref")) != str(payer_id):
        return "payer", attempt, None, None
    identities = list(PublishedPriceIdentity.objects.select_related("catalogue").filter(
        price_ref=attempt.stripe_price_id, catalogue__app=app)[:2])
    if len(identities) != 1:
        return "identity", attempt, None, None
    identity = identities[0]
    try:
        plan = resolve_published_sale(identity.price_ref, {})
    except PublishedFulfilmentError:
        plan = None
    if not plan or attempt.plan_key != identity.offer_key:
        return "identity", attempt, None, None
    beneficiary = payload.get("beneficiary")
    team = getattr(attempt, "team_uuid", None)
    if team and (plan.kind not in ("team_package", "team_subscription") or payload["environment"] != attempt.team_environment):
        return "team_scope", attempt, identity, plan
    if (not isinstance(beneficiary, dict) or
            beneficiary.get("type") != ({"team_package": "team", "team_subscription": "team", "object_subscription": "project"}.get(plan.kind, "personal")) or
            is_object != (plan.kind == "object_subscription") or
            beneficiary.get("id") != (attempt.subject.object_key if is_object else str(team or payer_id))):
        return "beneficiary_mismatch", attempt, identity, plan
    price = payload.get("price")
    expected = {"offer_key": identity.offer_key, "term": identity.term,
                "currency": identity.currency, "offer_revision": identity.catalogue.revision,
                "price_ref": identity.price_ref, "amount_minor": identity.amount_minor}
    if (not isinstance(price, dict) or any(price.get(k) != v or type(price.get(k)) is not type(v)
                                            for k, v in expected.items())
            or type(payload.get("amount_paid_minor")) is not int
            or payload.get("amount_paid_minor") != identity.amount_minor
            or (payload.get("currency") != identity.currency and payload.get("kind") not in ("refund_confirmed", "withdrawal_confirmed"))):
        return "price", attempt, identity, plan
    ref = payload.get("contract_ref")
    if PaymentDelivery.objects.filter(purchase_ref=attempt.reference,
            kind="payment_confirmed", status="applied").exclude(contract_ref=ref).exists():
        return "contract_binding", attempt, identity, plan
    if is_object and payload.get("kind") == "payment_confirmed" and attempt.subject.subscriptions.filter(blocks_purchase=True).exclude(stripe_subscription_id=ref).exists():
        return "contract_binding", attempt, identity, plan
    if plan.kind == "team_subscription" and not team:
        return "team_scope", attempt, identity, plan
    if plan.kind in ("team_package", "team_subscription"):
        from .models import TeamPackage
        package = TeamPackage.objects.filter(stripe_ref=ref).first()
        if package and package.purchase_attempt_id != (attempt.pk if team else None):
            return "team_purchase_mismatch", attempt, identity, plan
        if team and payload.get("kind") == "payment_confirmed":
            seq = payload.get("sequence")
            if package and type(seq) is int and seq <= package.term_revision:
                previous = PaymentDelivery.objects.filter(contract_ref=ref, sequence=seq,
                    status="applied", kind="payment_confirmed").first()
                restore = pending is not None and plan.kind == "team_subscription" and previous is None
                if not restore and (not previous or dict(previous.payload, delivery_id=None) != dict(payload, delivery_id=None)):
                    return "team_term_conflict", attempt, identity, plan
            elif PaymentDelivery.objects.filter(status="applied", kind="payment_confirmed",
                    payload__payment_ref=payload.get("payment_ref")).exists():
                return "team_payment_reused", attempt, identity, plan
    contract = Contract.objects.filter(stripe_object_id=ref).first()
    sub = Subscription.objects.filter(stripe_subscription_id=ref).first()
    purchase = Purchase.objects.filter(stripe_object_id=ref).first()
    object_sub = ObjectSubscription.objects.filter(stripe_subscription_id=ref).first()
    if is_object and sub:
        return "contract_binding", attempt, identity, plan
    if object_sub and (not is_object or object_sub.subject_id != attempt.subject_id or object_sub.payer_id != payer_id):
        return "contract_binding", attempt, identity, plan
    if ((sub or object_sub or purchase or contract) and (not contract or not contract.published_price_id)):
        return "legacy_contract", attempt, identity, plan
    if contract and (contract.user_id != payer_id or contract.app != app
                     or contract.published_price_id != identity.pk):
        return "contract_binding", attempt, identity, plan
    try:
        start = parse_datetime(payload.get("term_start") or "")
        end = parse_datetime(payload.get("term_end") or "")
        occurred = parse_datetime(payload.get("occurred_at") or "")
        if (not all((start, end, occurred)) or any(timezone.is_naive(x) for x in (start, end, occurred))
                or end <= start):
            raise ValueError
        if identity.term == "year":
            windows(start, end)
        if identity.term == "month":
            if plan.kind == "team_subscription" and package:
                anchor = package.starts_at
                current = boundary(start, 0)
                offset = (current.year - anchor.year) * 12 + current.month - anchor.month
                if offset < 0 or start != boundary(anchor, offset) or end != boundary(anchor, offset + 1):
                    raise ValueError
            elif (plan.kind == "team_subscription" and type(payload.get("sequence")) is int
                  and payload["sequence"] > 1 and _last_sequence(ref) == 0):
                # The first payment supplies the anchor. Revalidate held rows in sequence.
                if boundary(start, 1).date().replace(day=1) != boundary(end, 0).date().replace(day=1):
                    raise ValueError
            elif end != boundary(start, 1):
                raise ValueError
        if plan.kind == "team_package" and end != boundary(start, plan.term_months):
            raise ValueError
        if identity.term == "once" and plan.kind not in ("token_package", "team_package"):
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        return "term", attempt, identity, plan
    if (not isinstance(ref, str) or not ref or len(ref) > 255
            or not isinstance(payload.get("payment_ref"), str) or not payload["payment_ref"]
            or not isinstance(payload.get("kind"), str) or len(payload["kind"]) > 32
            or type(payload.get("sequence")) is not int or payload["sequence"] < 1):
        return "payload", attempt, identity, plan
    if restore:
        from .team_terms import matches_recorded_payment
        if not matches_recorded_payment(pending, attempt, package, contract, plan, start, end, occurred, _effect(payload)):
            return "team_term_conflict", attempt, identity, plan
        return "recorded_team_payment", attempt, identity, plan
    if (payload["kind"] == "payment_confirmed" and payload["sequence"] > 1 and contract
            and contract.status not in ("ended", "withdrawn")
            and payload["sequence"] == _last_sequence(ref) + 1  # later sequences stay pending and are checked in order
            and not PaymentDelivery.objects.filter(effect_key=_effect(payload), status="applied").exists()):
        latest_end = ContractPayment.objects.filter(contract=contract).aggregate(v=Max("term_end"))["v"]
        if latest_end and (start != latest_end or end <= latest_end):
            return "term_gap", attempt, identity, plan
    return "", attempt, identity, plan


def _row(payload, status, reason="", effect_key=None):
    sequence = payload.get("sequence")
    return PaymentDelivery.objects.create(
        delivery_id=str(payload.get("delivery_id") or "")[:255],
        contract_ref=str(payload.get("contract_ref") or "")[:255],
        purchase_ref=str(payload.get("purchase_ref") or "")[:64],
        sequence=sequence if type(sequence) is int and 0 <= sequence <= 9223372036854775807 else 0,
        kind=str(payload.get("kind") or "")[:32], payload=payload,
        status=status, reason=reason, effect_key=effect_key)


def _effect(payload):
    keys = ("contract_ref", "kind", "term_start", "payment_ref")
    parts = [str(payload[k]) for k in keys]
    if payload["kind"] in ("refund_confirmed", "withdrawal_confirmed"):
        parts.extend((str(payload.get("refund_minor")), str(payload.get("refund_id") or "")))
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def _apply(row, attempt, identity, plan):
    if plan.kind == "object_subscription":
        from .central_object_delivery import apply_object_payment
        return apply_object_payment(row, attempt, identity, plan)
    p = row.payload
    start, end, occurred = (parse_datetime(p[k]) for k in ("term_start", "term_end", "occurred_at"))
    ref = p["contract_ref"]
    is_team = plan.kind in ("team_package", "team_subscription")
    grant_ref = f"stripe:team:{ref}" if is_team else f"stripe:checkout:{ref}"
    tokens = plan.token_allowance if plan.kind == "team_package" else (plan.tokens or 0 if identity.term == "once" else 0)
    purchase, _ = Purchase.objects.get_or_create(stripe_object_id=ref, defaults={
        "user": attempt.user, "kind": plan.kind,
        "plan_key": plan.key, "stripe_payment_intent_id": p["payment_ref"],
        "amount_paid_cents": identity.amount_minor, "currency": identity.currency,
        "purchased_at": occurred, "term_start": start, "term_end": end,
        "tokens_granted": tokens,
        "grant_references": [grant_ref] if identity.term == "once" and tokens else [],
    })
    contract, _ = create_contract_for_purchase(purchase, plan, published_price=identity)
    if is_team:
        if plan.kind == "team_subscription":
            from .team_billing import apply_recurring_paid_term
            apply_recurring_paid_term(attempt, row, plan, start, end, timezone.now())
        elif attempt.team_uuid:
            from .team_billing import apply_paid_term
            apply_paid_term(attempt, row, plan, start, end)
        else:
            fulfil_team_package(attempt.user, plan.key, ref, plan.seats, tokens, start, end)
    elif identity.term == "once":
        credit_purchase(attempt.user, plan.tokens, reference=f"stripe:checkout:{ref}")
    else:
        sub, _ = Subscription.objects.update_or_create(stripe_subscription_id=ref, defaults={
            "user": attempt.user, "plan_key": plan.key, "stripe_price_id": identity.price_ref,
            "status": "active", "current_period_start": start, "current_period_end": end,
            "paid_term_start": start, "paid_term_end": end})
        if identity.term == "year":
            issue_due_installments(sub, plan=plan)
        else:
            grant_period(attempt.user, plan, ref, start.timestamp(), end.timestamp())
    record_payment(contract, invoice_id="", payment_ref=p["payment_ref"], charge="",
                   amount=identity.amount_minor, currency=identity.currency, paid_at=occurred,
                   term_start=start, term_end=end,
                   billing_reason="initial" if row.sequence == 1 else "renewal")
    attempt.status = "paid"
    attempt.save(update_fields=("status", "updated_at"))
    row.status, row.applied_at = "applied", timezone.now()
    row.save(update_fields=("status", "applied_at"))


def _lifecycle(row, attempt):
    if isinstance(attempt, ObjectCheckoutAttempt):
        from .central_object_delivery import apply_object_lifecycle
        return apply_object_lifecycle(row, attempt)
    p = row.payload
    sub = Subscription.objects.select_for_update().filter(stripe_subscription_id=row.contract_ref).first()
    contract = Contract.objects.select_for_update().filter(stripe_object_id=row.contract_ref).first()
    if row.kind in ("payment_failed", "payment_expired"):
        if sub and sub.status == "active" and not sub.ended_at and (not contract or contract.status not in ("ended", "withdrawn")):
            sub.status = "past_due"
            sub.save(update_fields=("status",))
        if not sub and attempt.status != "paid":
            attempt.status = "failed" if row.kind == "payment_failed" else "expired"
            attempt.save(update_fields=("status", "updated_at"))
            if attempt.team_uuid and hasattr(attempt, "team_subscription_claim"):
                from .team_terms import release_team_claim
                release_team_claim(attempt)
    elif row.kind == "cancellation_scheduled":
        if sub and not sub.ended_at and sub.status != "canceled" and contract and contract.status not in ("ended", "withdrawn"):
            sub.cancel_at_period_end = True
            sub.save(update_fields=("cancel_at_period_end",))
            contract.status = "cancellation_scheduled"
            contract.cancel_effective_at = sub.current_period_end
            contract.save(update_fields=("status", "cancel_effective_at", "updated_at"))
        elif contract and contract.kind == "team_subscription" and contract.status not in ("ended", "withdrawn"):
            from .models import TeamPackage
            package = TeamPackage.objects.select_for_update().filter(stripe_ref=row.contract_ref).first()
            if package:
                contract.status = "cancellation_scheduled"
                contract.cancel_effective_at = package.ends_at
                contract.save(update_fields=("status", "cancel_effective_at", "updated_at"))
    elif row.kind == "entitlement_ended":
        occurred = parse_datetime(p["occurred_at"])
        if sub and not sub.ended_at:
            end_installments(sub, occurred)
            sub.status, sub.ended_at, sub.cancel_at_period_end = "canceled", occurred, False
            sub.save(update_fields=("status", "ended_at", "cancel_at_period_end"))
        if contract and contract.kind == "team_subscription":
            from .models import TeamPackage
            from .team_grants import end_team_entitlement
            package = TeamPackage.objects.select_for_update().filter(stripe_ref=row.contract_ref).first()
            if package:
                end_team_entitlement(package, occurred)
                if package.ends_at > occurred:
                    package.ends_at = occurred
                    package.save(update_fields=("ends_at",))
        if contract and contract.kind == "team_package":
            from .models import TeamPackage
            TeamPackage.objects.filter(stripe_ref=contract.stripe_object_id, ends_at__gt=occurred).update(ends_at=occurred)
        if contract and contract.status != "withdrawn":
            contract.status = "ended"
            contract.save(update_fields=("status", "updated_at"))
    row.status, row.applied_at = "applied", timezone.now()
    row.save(update_fields=("status", "applied_at"))


def _last_sequence(contract_ref):
    return PaymentDelivery.objects.filter(contract_ref=contract_ref).filter(
        models.Q(status="applied") | models.Q(status="duplicate", reason="effect_consumed")
    ).aggregate(v=Max("sequence"))["v"] or 0


def _reject(row, reason):
    """A rejected row never consumes its effect, so a corrected redelivery of the same sequence can apply."""
    row.status, row.reason, row.effect_key = "rejected", reason, None
    row.save(update_fields=("status", "reason", "effect_key"))


def _advance(row, attempt, identity, plan):
    last = _last_sequence(row.contract_ref)
    if row.sequence <= last:
        row.status, row.reason = "duplicate", "sequence"
    elif row.sequence > last + 1:
        return "pending"
    elif row.kind == "payment_confirmed":
        ended = Contract.objects.filter(stripe_object_id=row.contract_ref, status__in=("ended", "withdrawn")).exists()
        ended = ended or Subscription.objects.filter(stripe_subscription_id=row.contract_ref).filter(
            models.Q(status="canceled") | models.Q(ended_at__isnull=False)).exists()
        ended = ended or ObjectSubscription.objects.filter(stripe_subscription_id=row.contract_ref).filter(
            models.Q(status="canceled") | models.Q(ended_at__isnull=False)).exists()
        if (not ended and getattr(attempt, "team_uuid", None) and row.sequence > 1
                and parse_datetime(row.payload["term_start"]) > timezone.now()):
            return "pending"
        if ended:
            _reject(row, "contract_ended")
            return "rejected"
        else:
            from .team_terms import TeamClaimConflict
            try:
                with transaction.atomic():
                    _apply(row, attempt, identity, plan)
            except TeamClaimConflict as exc:
                _reject(row, str(exc))
                return "rejected"
            return "applied"
    elif row.kind in ("payment_failed", "payment_expired", "cancellation_scheduled", "entitlement_ended"):
        _lifecycle(row, attempt)
        return "applied"
    elif row.kind in ("refund_confirmed", "withdrawal_confirmed"):
        from .payment_delivery_refunds import apply_confirmed_refund
        reason = apply_confirmed_refund(row)
        if not reason:
            row.status, row.applied_at = "applied", timezone.now()
            row.save(update_fields=("status", "applied_at"))
            return "applied"
        _reject(row, reason)
        return "rejected"
    else:
        _reject(row, "unsupported_kind")
        return "rejected"
    row.save(update_fields=("status", "reason"))
    return row.status


@transaction.atomic
def apply_delivery(payload):
    reason, attempt, identity, plan = _validate(payload)
    previous = PaymentDelivery.objects.filter(delivery_id=payload.get("delivery_id")).first()
    if previous:
        if getattr(attempt, "team_uuid", None) and previous.payload != payload:
            return "rejected"
        return "duplicate"
    if reason:
        _row(payload, "rejected", reason)
        return "rejected"
    if isinstance(attempt, ObjectCheckoutAttempt):
        ObjectBillingSubject.objects.select_for_update().get(pk=attempt.subject_id)
    else:
        get_user_model().objects.select_for_update().get(pk=attempt.user_id)
    # Recheck after acquiring the lock, including legacy/binding and deduplication.
    reason, attempt, identity, plan = _validate(payload)
    if PaymentDelivery.objects.filter(delivery_id=payload.get("delivery_id")).exists():
        return "duplicate"
    if reason:
        _row(payload, "rejected", reason)
        return "rejected"
    effect = _effect(payload)
    if PaymentDelivery.objects.filter(effect_key=effect).exists():
        consumed = payload["sequence"] == _last_sequence(payload["contract_ref"]) + 1
        _row(payload, "duplicate", "effect_consumed" if consumed else "effect")
        if consumed:
            apply_pending(payload["contract_ref"])
        return "duplicate"
    row = _row(payload, "pending", effect_key=effect)
    result = _advance(row, attempt, identity, plan)
    if result == "applied":
        apply_pending(row.contract_ref)
    return result


@transaction.atomic
def apply_pending(contract_ref):
    while True:
        last = _last_sequence(contract_ref)
        eligible = models.Q(sequence=last + 1)
        if last:
            # A restored receipt may predate an already applied renewal or end.
            eligible |= models.Q(sequence__lte=last, kind="payment_confirmed",
                contract_ref__in=Contract.objects.filter(kind="team_subscription",
                    stripe_object_id=contract_ref).values("stripe_object_id"))
        row = PaymentDelivery.objects.select_for_update().filter(
            eligible, contract_ref=contract_ref, status="pending").order_by("sequence", "pk").first()
        if not row:
            return
        reason, attempt, identity, plan = _validate(row.payload, pending=row)
        if reason and reason != "recorded_team_payment":
            _reject(row, reason)
            if row.sequence <= last:
                continue
            return
        if isinstance(attempt, ObjectCheckoutAttempt):
            ObjectBillingSubject.objects.select_for_update().get(pk=attempt.subject_id)
        else:
            get_user_model().objects.select_for_update().get(pk=attempt.user_id)
        reason, attempt, identity, plan = _validate(row.payload, pending=row)
        if reason == "recorded_team_payment":
            # Only the receipt was rolled back. Never repeat financial effects.
            row.status, row.applied_at = "applied", timezone.now()
            row.save(update_fields=("status", "applied_at"))
            continue
        if row.sequence <= last and not reason:
            reason = "team_term_conflict"
        if reason:
            _reject(row, reason)
            if row.sequence <= last:
                continue
            return
        if _advance(row, attempt, identity, plan) != "applied":
            return
