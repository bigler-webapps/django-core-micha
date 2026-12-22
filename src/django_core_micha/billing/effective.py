"""Effective billing entitlements derived locally; no stored rules or revisions.

The group comes from ``ai_policy.groups.group_for`` (superuser -> operator,
assigned -> privileged, else user). A user's features come from the catalogue
entries of the active central subscription, the team purchase of the user's team
and the trial; privileged and operator users hold every declared feature without
buying.
Usage limits are enforced centrally by the USD cap in ``ai_policy``, so every
``LIMITS`` field is None here. No request data is trusted here.
"""
from dataclasses import dataclass
from datetime import datetime

from django.apps import apps
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from .models import CentralPurchase, Subscription, TeamPackage, TeamSeat, TrialActivation
from .purchase_catalogue import declared_features, entry, features_of

LIMITS = ("monthly_tokens", "monthly_chf", "request_chf", "warning")


def billing_group(user):
    """The user's group: operator, privileged or user; the first two pay no tokens."""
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


def _purchased_products(user, app, now):
    """Product ids of the active personal subscription, team purchase and trial, in this order."""
    from .team_service import entitling_team_purchase
    subscription = CentralPurchase.objects.filter(user=user, app=app, kind="personal_monthly",
        status__in=CentralPurchase.ENTITLING, period_end__gt=now).order_by("-period_end", "-pk").first()
    team = entitling_team_purchase(user, app, now)
    trial = TrialActivation.objects.filter(user=user, app=app, ends_at__gt=now).first()
    return [row.product_id for row in (subscription, team, trial) if row]


def resolve_effective_billing(*, app, user, paid_plan=None, now=None):
    """Return current local entitlements; None for another app or an unauthenticated user."""
    if not app or app != getattr(settings, "DCM_BILLING_APP", None) or not getattr(user, "is_authenticated", False) or user.pk is None:
        return None
    now = now or timezone.now()
    group = billing_group(user)
    products = _purchased_products(user, app, now)
    if group in ("privileged", "operator"):
        features = {item["key"] for item in declared_features()}
    else:
        features = {key for product_id in products for key in features_of(entry(product_id))}
    plan = products[0] if products else _underlying_plan(user, now)
    return EffectiveBilling(group=group, plan=plan, features=frozenset(features),
        monthly_tokens=None, monthly_chf=None, request_chf=None, warning=None,
        purchase_allowed=group != "operator", expires_at=None, reason=None,
        internal_usage=group == "operator")


def require_purchase_permission(*, app, user, paid_plan=None, now=None):
    """Return current authorization or raise before starting a purchase."""
    result = resolve_effective_billing(app=app, user=user, paid_plan=paid_plan, now=now)
    if result is None or not result.purchase_allowed:
        raise PermissionDenied("Billing purchase is not authorized")
    return result
