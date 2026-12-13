"""Issue paid annual allowances without replaying prior installments."""
import hashlib
from django.db import transaction
from django.utils import timezone

from .installment_schedule import windows
from .models import AnnualInstallment, Contract, Subscription, TokenAccount, TokenEntry
from .services import grant_tokens


def _plan(subscription):
    from .published_fulfilment import resolve_published_sale
    if subscription.stripe_price_id:
        return resolve_published_sale(subscription.stripe_price_id, {})
    contract = Contract.objects.select_related("published_price__catalogue").filter(
        stripe_object_id=subscription.stripe_subscription_id, published_price__isnull=False).first()
    if not contract:
        return None
    return resolve_published_sale(contract.published_price.price_ref, {})


def _reference(subscription, start, index):
    digest = hashlib.sha256(subscription.stripe_subscription_id.encode()).hexdigest()
    return f"stripe:{subscription.stripe_subscription_id[:100]}:installment:{digest}:{int(start.timestamp())}:{index}"


def issue_due_installments(subscription, now=None, *, plan=None):
    now = now or timezone.now()
    with transaction.atomic():
        sub = Subscription.objects.select_for_update().get(pk=subscription.pk)
        plan = plan or _plan(sub)
        if not plan or getattr(plan, "cadence", None) != "monthly_installments":
            return []
        start, end = sub.current_period_start, sub.current_period_end
        if (not start or not end or sub.paid_term_start != start or sub.paid_term_end != end
                or plan.token_allowance <= 0 or now < start or now >= end
                or sub.status not in ("active", "trialing", "past_due")):
            return []
        # A legacy lump-sum grant for this paid term precludes installments.
        legacy_reference = f"stripe:{sub.stripe_subscription_id}:{int(start.timestamp())}"
        if TokenEntry.objects.filter(account__user=sub.user, kind="grant", reference=legacy_reference).exists():
            return []
        contract = Contract.objects.filter(stripe_object_id=sub.stripe_subscription_id).first()
        if (contract and contract.status in ("withdrawn", "ended")) or (sub.ended_at and sub.ended_at < end):
            return []
        made = []
        for index, (due, expiry) in enumerate(windows(start, end)):
            if due > now:
                break
            if AnnualInstallment.objects.filter(subscription=sub, term_start=start, index=index).exists():
                continue
            grant = None
            status = "missed" if expiry <= now else "granted"
            if status == "granted":
                grant = grant_tokens(sub.user, plan.token_allowance, expires_at=expiry,
                    reference=_reference(sub, start, index), purpose=f"plan:{plan.key}")
            made.append(AnnualInstallment.objects.create(subscription=sub, term_start=start,
                index=index, due_at=due, expires_at=expiry, amount=plan.token_allowance,
                status=status, grant=grant))
        return made


def end_installments(subscription, at):
    with transaction.atomic():
        sub = Subscription.objects.select_for_update().get(pk=subscription.pk)
        start, end = sub.current_period_start, sub.current_period_end
        plan = _plan(sub)
        if not start or not end or not plan or getattr(plan, "cadence", None) != "monthly_installments":
            return
        list(TokenAccount.objects.select_for_update().filter(user=sub.user))
        for index, (due, expiry) in enumerate(windows(start, end)):
            row, created = AnnualInstallment.objects.get_or_create(subscription=sub, term_start=start,
                index=index, defaults={"due_at": due, "expires_at": expiry, "amount": plan.token_allowance,
                    "status": "ended" if due >= at else "missed"})
            if not created and row.grant_id:
                entry = TokenEntry.objects.select_for_update().get(pk=row.grant_id)
                if entry.remaining and entry.expires_at > at:
                    left = entry.remaining
                    entry.remaining = 0
                    entry.expires_at = at
                    entry.save(update_fields=("remaining", "expires_at"))
                    TokenEntry.objects.get_or_create(account=entry.account, kind="expiry", reference=f"expiry:{entry.pk}",
                        defaults={"amount": -left, "purpose": "ended grant"})


def end_refunded_payment(payment, at):
    """End only a fully refunded purchase belonging to the current paid term."""
    contract = payment.contract
    purchase = contract.purchase
    if (contract.kind != "subscription" or payment.amount_paid_cents <= 0 or
            payment.refunded_cents < payment.amount_paid_cents):
        return
    start, end = payment.term_start, payment.term_end
    if not start or not end:
        if not purchase or purchase.stripe_payment_intent_id != payment.stripe_payment_intent_id:
            return
        start, end = purchase.term_start, purchase.term_end
    if not start or not end:
        return
    sub = Subscription.objects.select_for_update().filter(
        stripe_subscription_id=contract.stripe_object_id, user=contract.user,
        current_period_start=start, current_period_end=end).first()
    plan = _plan(sub) if sub else None
    if (sub and plan and getattr(plan, "cadence", None) == "monthly_installments"
            and sub.current_period_start and sub.current_period_start <= at < sub.current_period_end):
        end_installments(sub, at)
        sub.status = "canceled"
        sub.ended_at = at
        sub.cancel_at_period_end = False
        sub.save(update_fields=("status", "ended_at", "cancel_at_period_end"))
