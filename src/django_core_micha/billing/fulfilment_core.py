"""Payment-provider-independent ledger effects."""
from datetime import datetime, timezone

from .models import ContractPayment, TeamPackage
from .services import grant_tokens


def grant_period(user, plan, subscription_id, period_start, period_end):
    if not user or not plan or plan.token_allowance <= 0 or not period_end:
        return
    start_key = str(int(period_start or period_end))
    grant_tokens(user, plan.token_allowance,
                 expires_at=datetime.fromtimestamp(int(period_end), tz=timezone.utc),
                 reference=f"stripe:{subscription_id}:{start_key}", purpose=f"plan:{plan.key}")


def fulfil_team_package(user, plan_key, ref, seats, allowance, starts, ends):
    package, created = TeamPackage.objects.get_or_create(stripe_ref=str(ref), defaults={
        "owner": user, "plan_key": plan_key, "seats": seats, "starts_at": starts, "ends_at": ends})
    if created and allowance:
        grant_tokens(package, allowance, expires_at=ends,
                     reference=f"stripe:team:{ref}", purpose=f"plan:{plan_key}")
    return package


def record_payment(contract, *, invoice_id, payment_ref, charge, amount, currency,
                   paid_at, term_start, term_end, billing_reason):
    if invoice_id:
        existing = ContractPayment.objects.filter(stripe_invoice_id=invoice_id).first()
        if existing:
            return existing
    return ContractPayment.objects.create(
        contract=contract, stripe_invoice_id=invoice_id,
        stripe_payment_intent_id=payment_ref, stripe_charge_id=charge,
        amount_paid_cents=amount, currency=currency, paid_at=paid_at,
        term_start=term_start, term_end=term_end, billing_reason=billing_reason)
