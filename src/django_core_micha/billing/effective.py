"""Effective billing entitlements derived locally; no stored rules or revisions.

The group comes from ``ai_policy.groups.group_for`` (superuser -> operator,
assigned -> privileged, else user). In a paid app (``DCM_AI_PAID``) a user's
features come from the catalogue entries of the active central subscription, the
team purchase of the user's team and the trial; privileged and operator users
hold every declared feature without buying. In a free app everybody holds every
declared feature and nobody may purchase.
Usage limits are enforced centrally by the USD cap in ``ai_policy``, so every
``LIMITS`` field is None here. No request data is trusted here.
"""
from dataclasses import dataclass
from datetime import datetime

from django.apps import apps
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from django_core_micha.ai_policy.paid_declaration import ai_paid

from .models import CentralPurchase, TrialActivation
from .purchase_catalogue import declared_features, entry, features_of
from .services import entitled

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


def _purchased_products(user, app, now):
    """Product ids of the active personal subscription, team purchase and trial, in this order."""
    from .team_service import entitling_team_purchase
    subscription = CentralPurchase.objects.filter(entitled(now), user=user, app=app,
        kind="personal_monthly").order_by("-period_end", "-pk").first()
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
    paid = ai_paid()
    if not paid or group in ("privileged", "operator"):
        features = {item["key"] for item in declared_features()}
    else:
        features = {key for product_id in products for key in features_of(entry(product_id))}
    plan = products[0] if products else "free"
    return EffectiveBilling(group=group, plan=plan, features=frozenset(features),
        monthly_tokens=None, monthly_chf=None, request_chf=None, warning=None,
        purchase_allowed=paid and group != "operator", expires_at=None, reason=None,
        internal_usage=group == "operator")


def require_purchase_permission(*, app, user, paid_plan=None, now=None):
    """Return current authorization or raise before starting a purchase."""
    result = resolve_effective_billing(app=app, user=user, paid_plan=paid_plan, now=now)
    if result is None or not result.purchase_allowed:
        raise PermissionDenied("Billing purchase is not authorized")
    return result
