"""Server-only, revisioned billing policy snapshots and effective entitlements.

A group payload contains limits and a privileged plan; an account payload names
its group and may override limits. Null means no override/cap; zero is a limit.
Revocations are retained as empty tombstones. No request data is trusted here.
"""
from dataclasses import dataclass
from datetime import datetime

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.module_loading import import_string

from .models import BillingRuleSnapshot, FreeAccess, Subscription, TeamPackage, TeamSeat

LIMITS = ("monthly_tokens", "monthly_chf", "request_chf", "warning")
FIELDS = set(LIMITS) | {"purchase_allowed", "plan", "group", "expires_at", "reason", "caps"}


def _validate(app, scope_type, scope_key, revision, revoked, payload):
    if not isinstance(app, str) or not app or len(app) > 80:
        raise ValueError("invalid app")
    if scope_type not in ("group", "account") or not isinstance(scope_key, str) or not scope_key or len(scope_key) > 128:
        raise ValueError("invalid scope")
    if scope_type == "group" and scope_key not in ("user", "privileged", "operator"):
        raise ValueError("invalid group")
    if type(revision) is not int or revision <= 0 or type(revoked) is not bool:
        raise ValueError("invalid revision or revocation")
    if not isinstance(payload, dict) or set(payload) - FIELDS or (revoked and payload):
        raise ValueError("invalid payload")
    if scope_type == "group" and "group" in payload:
        raise ValueError("group assignment must be account scoped")
    if "group" in payload and payload["group"] not in ("user", "privileged"):
        raise ValueError("operator cannot be assigned")
    for key in LIMITS:
        value = payload.get(key)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError("limits must be nonnegative integers")
    caps = payload.get("caps", {})
    if not isinstance(caps, dict) or set(caps) - set(LIMITS):
        raise ValueError("invalid caps")
    for value in caps.values():
        if type(value) is not int or value < 0:
            raise ValueError("caps must be nonnegative integers")
    if "purchase_allowed" in payload and type(payload["purchase_allowed"]) is not bool:
        raise ValueError("invalid purchase permission")
    for key in ("plan", "reason"):
        if key in payload and (not isinstance(payload[key], str) or not payload[key]):
            raise ValueError("invalid " + key)
    if "expires_at" in payload:
        value = payload["expires_at"]
        parsed = parse_datetime(value) if isinstance(value, str) else None
        if not parsed or timezone.is_naive(parsed):
            raise ValueError("expiry must be an aware ISO datetime")
    if scope_type == "account" and not revoked and "group" not in payload:
        raise ValueError("account group is required")


def store_billing_snapshot(*, app, scope_type, scope_key, revision, revoked, payload):
    """Atomically accept newer production revisions; identical replays are safe."""
    _validate(app, scope_type, scope_key, revision, revoked, payload)
    with transaction.atomic():
        row, created = BillingRuleSnapshot.objects.get_or_create(
            app=app, scope_type=scope_type, scope_key=scope_key,
            defaults={"revision": revision, "revoked": revoked, "payload": payload},
        )
        if created:
            return row
        row = BillingRuleSnapshot.objects.select_for_update().get(pk=row.pk)
        if revision < row.revision or (revision == row.revision and (row.revoked != revoked or row.payload != payload)):
            raise ValueError("stale or conflicting billing revision")
        if revision > row.revision:
            row.revision, row.revoked, row.payload = revision, revoked, payload
            row.save(update_fields=("revision", "revoked", "payload"))
        return row


def _callable(setting):
    value = getattr(settings, setting, None)
    return import_string(value) if isinstance(value, str) else value


def _active(row, now):
    if row is None or row.revoked:
        return False
    expiry = row.payload.get("expires_at")
    return not expiry or now < parse_datetime(expiry)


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
    """Return current local policy, or None when managed access is unavailable.

    DCM_BILLING_OPERATOR_ATTESTATION(app, user) is a trusted opt-in callable.
    DCM_BILLING_PLAN_FEATURES(app, plan) maps plans, including free, to keys.
    CHF values are nonnegative integer minor units; token and warning values are integers.
    """
    if not app or app != getattr(settings, "DCM_BILLING_APP", None) or not getattr(user, "is_authenticated", False) or user.pk is None:
        return None
    attest, features_for = _callable("DCM_BILLING_OPERATOR_ATTESTATION"), _callable("DCM_BILLING_PLAN_FEATURES")
    if not callable(features_for):
        if not _purchase_only:
            return None
        features_for = lambda app, plan: ()
    with transaction.atomic():
        rows = list(BillingRuleSnapshot.objects.select_for_update().filter(app=app).filter(
            scope_type="group") | BillingRuleSnapshot.objects.select_for_update().filter(
                app=app, scope_type="account", scope_key=str(user.pk)))
        now = now or timezone.now()
        account = next((r for r in rows if r.scope_type == "account"), None)
        operator = getattr(user, "is_active", True) and callable(attest) and attest(app, user) is True
        if operator:
            group = "operator"
        elif _active(account, now):
            group = account.payload["group"]
        elif account and (account.revoked or account.payload.get("group") == "privileged"):
            group = "user"
        else:
            return None
        rule = next((r for r in rows if r.scope_type == "group" and r.scope_key == group), None)
        expired_privileged_rule = not _active(rule, now) and group == "privileged"
        if expired_privileged_rule:
            group = "user"
            rule = next((r for r in rows if r.scope_type == "group" and r.scope_key == group), None)
        if not _active(rule, now):
            return None
        base = rule.payload
        personal = account.payload if _active(account, now) and not operator and not expired_privileged_rule else {}
        underlying = _underlying_plan(user, now)
        plan = base.get("plan") if group in ("privileged", "operator") else underlying
        if not isinstance(plan, str) or not plan:
            return None
        plans = {plan}
        if group == "privileged":
            plans.add(underlying)
        if FreeAccess.objects.filter(user=user, revoked_at__isnull=True, granted_at__lte=now).exists():
            plans.add("free")
        features = set()
        for feature_plan in plans:
            mapped = features_for(app, feature_plan)
            if not isinstance(mapped, (set, frozenset, list, tuple)) or any(not isinstance(x, str) or not x for x in mapped):
                return None
            features.update(mapped)
        user_rule = next((r for r in rows if r.scope_type == "group" and r.scope_key == "user"), None)
        has_paid_base = group == "privileged" and underlying != "free"
        if has_paid_base and not _active(user_rule, now):
            return None
        paid_base = user_rule.payload if has_paid_base else {}
        values = {}
        for key in LIMITS:
            value = personal.get(key)
            if value is None:
                value = base.get(key)
            paid_value = paid_base.get(key)
            if has_paid_base and key in ("monthly_chf", "request_chf") and paid_value is None:
                value = None
            elif key != "warning" and paid_value is not None:
                value = max(value, paid_value) if value is not None else paid_value
            caps = [c[key] for c in (base.get("caps", {}), personal.get("caps", {}), paid_base.get("caps", {})) if key in c]
            if caps:
                value = min([value] + caps) if value is not None else min(caps)
            values[key] = value
        if operator and (values["monthly_chf"] is None or values["request_chf"] is None):
            return None
        expiries = [parse_datetime(p["expires_at"]) for p in (base, personal) if p.get("expires_at")]
        return EffectiveBilling(group=group, plan=plan, features=frozenset(features),
            purchase_allowed=(personal.get("purchase_allowed", base.get("purchase_allowed", False))
                if operator or _active(account, now) else False),
            expires_at=min(expiries) if expiries else None, reason=personal.get("reason", base.get("reason")),
            internal_usage=operator, **values)


def require_purchase_permission(*, app, user, paid_plan=None, now=None):
    """Return current authorization or raise before starting a purchase."""
    result = resolve_effective_billing(app=app, user=user, paid_plan=paid_plan, now=now, _purchase_only=True)
    if result is None or not result.purchase_allowed:
        raise PermissionDenied("Billing purchase is not authorized")
    return result
