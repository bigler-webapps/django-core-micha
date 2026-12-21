"""Effective billing entitlements derived locally; no stored rules or revisions.

The group comes from ``ai_policy.groups.group_for`` (superuser -> operator,
assigned -> privileged, else user). Features come from the plan and free access.
Usage limits are enforced centrally by the USD cap in ``ai_policy``, so every
``LIMITS`` field is None here. No request data is trusted here.
"""
from dataclasses import dataclass
from datetime import datetime

from django.apps import apps
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from django.utils.module_loading import import_string

from .models import FreeAccess, Subscription, TeamPackage, TeamSeat

LIMITS = ("monthly_tokens", "monthly_chf", "request_chf", "warning")


def _callable(setting):
    value = getattr(settings, setting, None)
    return import_string(value) if isinstance(value, str) else value


def _group(user):
    if apps.is_installed("django_core_micha.ai_policy"):
        from django_core_micha.ai_policy.groups import group_for
        return group_for(user)
    is_operator = getattr(user, "is_superuser", False) and getattr(user, "is_active", False)
    return "operator" if is_operator else "user"


@dataclass(frozen=True)
class EffectiveBilling:
    group: str
    plan: str
    features: frozenset
    monthly_tokens: int | None
    monthly_chf: int | None
    request_chf: int | None
    warning: int | None
    purchase_allowed: bool
    expires_at: datetime | None
    reason: str | None
    internal_usage: bool


def _underlying_plan(user, now):
    subscription = Subscription.objects.filter(user=user, status__in=("active", "trialing", "past_due"),
        current_period_end__gt=now).order_by("-current_period_end", "-pk").first()
    if subscription:
        return subscription.plan_key
    seat = TeamSeat.objects.filter(user=user, active=True, package__starts_at__lte=now,
        package__ends_at__gt=now).select_related("package").order_by("-package__ends_at", "-pk").first()
    if seat:
        return seat.package.plan_key
    package = TeamPackage.objects.filter(owner=user, starts_at__lte=now, ends_at__gt=now).order_by("-ends_at", "-pk").first()
    return package.plan_key if package else "free"


def resolve_effective_billing(*, app, user, paid_plan=None, now=None, _purchase_only=False):
    """Return current local entitlements, or None when managed access is unavailable.

    DCM_BILLING_PLAN_FEATURES(app, plan) maps plans, including free, to keys.
    """
    if not app or app != getattr(settings, "DCM_BILLING_APP", None) or not getattr(user, "is_authenticated", False) or user.pk is None:
        return None
    features_for = _callable("DCM_BILLING_PLAN_FEATURES")
    if not callable(features_for):
        if not _purchase_only:
            return None
        features_for = lambda app, plan: ()
    now = now or timezone.now()
    group = _group(user)
    plan = _underlying_plan(user, now)
    plans = {plan}
    if FreeAccess.objects.filter(user=user, revoked_at__isnull=True, granted_at__lte=now).exists():
        plans.add("free")
    features = set()
    for feature_plan in plans:
        mapped = features_for(app, feature_plan)
        if not isinstance(mapped, (set, frozenset, list, tuple)) or any(not isinstance(x, str) or not x for x in mapped):
            return None
        features.update(mapped)
    return EffectiveBilling(group=group, plan=plan, features=frozenset(features),
        monthly_tokens=None, monthly_chf=None, request_chf=None, warning=None,
        purchase_allowed=group != "operator", expires_at=None, reason=None,
        internal_usage=group == "operator")


def require_purchase_permission(*, app, user, paid_plan=None, now=None):
    """Return current authorization or raise before starting a purchase."""
    result = resolve_effective_billing(app=app, user=user, paid_plan=paid_plan, now=now, _purchase_only=True)
    if result is None or not result.purchase_allowed:
        raise PermissionDenied("Billing purchase is not authorized")
    return result
