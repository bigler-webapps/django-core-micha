"""Verified team subscription visibility and management authorization."""
from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .config import central_payment_settings
from .metering import MeteringError
from .models import Contract, TeamBinding, TeamSubscriptionClaim
from .team_billing import check_actor


def verified_context(request):
    resolver = getattr(settings, "DCM_BILLING_TEAM_CONTEXT", None)
    context = resolver(request) if callable(resolver) else None
    try:
        check_actor(request.user, context, administer=True)
    except MeteringError:
        return None
    environment = central_payment_settings()[2]
    if context.can_purchase is not True or not environment or context.environment != environment:
        return None
    binding = TeamBinding.objects.filter(app=context.app, team=context.team, current=True).first()
    if binding and (binding.revoked or (context.package_id, context.revision) != (binding.package_id, binding.revision)):
        return None
    if not binding and (context.package_id is not None or context.revision is not None):
        return None
    return context


def team_state(request, context):
    now = timezone.now()
    claim = TeamSubscriptionClaim.objects.filter(app=context.app, environment=context.environment, team=context.team).first()
    pending = bool(claim and claim.pending_attempt_id)
    term = None if not claim else claim.paid_terms.filter(starts_at__lte=now, ends_at__gt=now).filter(
        Q(ended_at__isnull=True) | Q(ended_at__gt=now)).select_related("package", "checkout_attempt").order_by("-starts_at").first()
    blocking = bool(claim and claim.paid_terms.filter(ends_at__gt=now).filter(
        Q(ended_at__isnull=True) | Q(ended_at__gt=now)).exists())
    state = {"team_uuid": str(context.team), "can_purchase": not pending and not blocking,
             "pending": pending, "contract": None}
    if not term or term.checkout_attempt.user_id != request.user.pk:
        return state
    binding = TeamBinding.objects.filter(app=context.app, team=context.team, current=True, revoked=False,
                                         package_id=term.package_id, revision=context.revision).first()
    if not binding:
        return state
    contract = Contract.objects.filter(app=context.app, user=request.user, kind="team_subscription",
                                       stripe_object_id=term.package.stripe_ref).select_related("published_price").first()
    if not contract or not contract.published_price_id:
        return state
    price = contract.published_price
    cancelled = contract.status == "cancellation_scheduled"
    manageable = contract.status == "active"
    state["contract"] = {"reference": contract.reference, "plan_key": contract.plan_key,
        "interval": term.interval, "currency": price.currency, "amount_cents": price.amount_minor,
        "seats": term.package.seats, "credit_per_month": term.monthly_allowance,
        "current_period_start": term.starts_at.isoformat(), "current_period_end": term.ends_at.isoformat(),
        "renews": manageable, "cancel_at_period_end": cancelled,
        "can_portal": manageable or cancelled, "can_cancel": manageable}
    return state


def may_manage(request, contract):
    if contract.kind != "team_subscription":
        return True
    context = verified_context(request)
    if context is None:
        return False
    state = team_state(request, context)["contract"]
    return bool(state and state["reference"] == contract.reference)
