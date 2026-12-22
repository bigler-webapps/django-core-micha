"""Managed metering checks; callers hold the billing account row lock."""
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import Sum

from .effective import resolve_effective_billing
from .models import AISettlement, TeamPackage
from .purchase_catalogue import declared_features

TOKEN_PICO = 10**10


def managed_policy(owner, feature, paid_plan, now):
    # An app that declares no features is not checked, which preserves existing consumers.
    if not declared_features():
        return None
    # A team account has no unambiguous authenticated subject at this boundary.
    if isinstance(owner, TeamPackage):
        return None
    policy = resolve_effective_billing(app=getattr(settings, "DCM_BILLING_APP", ""),
                                       user=owner, paid_plan=paid_plan, now=now)
    if policy is None or feature not in policy.features:
        raise PermissionDenied("Billing feature is not authorized")
    return policy


def enforce_limits(account, policy, reserved, now):
    """Count open holds and unreversed usage within the current role's pool."""
    if policy.request_chf is not None and reserved > policy.request_chf * TOKEN_PICO:
        raise PermissionDenied("Billing request limit exceeded")
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    holds = account.ai_reservations.filter(status__in=("reserved", "uncertain"), internal_usage=policy.internal_usage).aggregate(
        value=Sum("reserved_pico"))["value"] or 0
    settled = AISettlement.objects.filter(reservation__account=account, created_at__gte=month_start,
        created_at__lte=now, reversal__isnull=True, reservation__internal_usage=policy.internal_usage).aggregate(value=Sum("actual_pico"))["value"] or 0
    total = holds + settled + reserved
    for limit in (policy.monthly_chf,):
        if limit is not None and total > limit * TOKEN_PICO:
            raise PermissionDenied("Billing monthly limit exceeded")


def allowance_for(account, policy, reserved, now):
    """Reserve allowance against all monthly usage, including pending holds."""
    if not policy or policy.internal_usage or policy.monthly_tokens is None:
        return 0
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    holds = account.ai_reservations.filter(status__in=("reserved", "uncertain"),
        internal_usage=False).aggregate(value=Sum("reserved_pico"))["value"] or 0
    used = AISettlement.objects.filter(reservation__account=account,
        reservation__internal_usage=False, created_at__gte=month_start,
        created_at__lte=now, reversal__isnull=True).aggregate(value=Sum("actual_pico"))["value"] or 0
    return min(reserved, max(0, policy.monthly_tokens * TOKEN_PICO - holds - used))
