"""Apply the current state of each central purchase; applying the same state again changes nothing."""
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import team_service
from .central_payments import CentralPaymentClient, CentralRefused, CentralUnavailable
from .models import BillingTeam, CentralPurchase, TokenAccount, TokenEntry
from .purchase_catalogue import declared_features, features_setting_problem
from .services import credit_purchase, grant_tokens

log = logging.getLogger(__name__)

SUBSCRIPTION_KINDS = ("personal_monthly", "team_monthly")
KINDS = (*SUBSCRIPTION_KINDS, "token_package")
STATUSES = ("pending", "active", "cancel_scheduled", "ended", "refunded")
ENTITLING = CentralPurchase.ENTITLING
_MAX_ID = 200  # the ledger references built from the id must fit their column


class InvalidPurchase(ValueError):
    pass


def _text(value, limit):
    if not isinstance(value, str) or not value or len(value) > limit:
        raise InvalidPurchase("invalid_purchase")
    return value


def _time(value):
    if value is None:
        return None
    parsed = parse_datetime(value) if isinstance(value, str) else None  # raises ValueError for impossible dates
    if parsed is None or timezone.is_naive(parsed):
        raise InvalidPurchase("invalid_purchase")
    return parsed


def parse_purchase(item):
    """The validated fields of one purchase of the contract, or ``None`` when its shape is invalid."""
    if not isinstance(item, dict):
        return None
    try:
        data = {
            "purchase_id": _text(item.get("id"), _MAX_ID),
            "account_ref": _text(item.get("account_ref"), 255),
            "product_id": _text(item.get("product_id"), 80),
            "kind": _text(item.get("kind"), 24),
            "status": _text(item.get("status"), 24),
            "period_start": _time(item.get("period_start")),
            "period_end": _time(item.get("period_end")),
            "remote_updated_at": _time(item.get("updated_at")),
        }
    except ValueError:
        return None
    tokens = item.get("tokens_per_period")
    tokens = 0 if tokens is None else tokens
    if type(tokens) is not int or not 0 <= tokens < 2**63 or data["status"] not in STATUSES:
        return None
    # A running subscription without its period can neither be granted nor expire.
    if (data["kind"] in SUBSCRIPTION_KINDS and data["status"] in ENTITLING
            and not (data["period_start"] and data["period_end"])):
        return None
    data["tokens_per_period"] = tokens
    return data


def _user_for(account_ref):
    model = get_user_model()
    try:
        user = model.objects.filter(pk=model._meta.pk.to_python(account_ref)).first()
    except (ValidationError, ValueError, OverflowError):
        return None
    return user if user is not None and str(user.pk) == account_ref else None


def _remove_credits(account, credits, prefix, purpose, app):
    """Empty the given credit entries of one account, with one ledger row each."""
    for row in credits.select_for_update().filter(account=account, remaining__gt=0):
        removed = row.remaining
        row.remaining = 0
        row.save(update_fields=("remaining",))
        TokenEntry.objects.get_or_create(account=account, kind="expiry", reference=f"{prefix}:{row.pk}",
            defaults={"amount": -removed, "purpose": purpose, "app": app})


def _remove_refunded(user, purchase_id, app):
    """Take the remaining tokens of one refunded purchase out of the user's account."""
    account = TokenAccount.objects.select_for_update().filter(user=user).first()
    if account is None:
        return
    reference = f"purchase:{purchase_id}"
    credits = TokenEntry.objects.filter(
        Q(reference=reference) | Q(reference__startswith=f"{reference}:"), kind__in=("grant", "purchase"))
    _remove_credits(account, credits, "refund", "refunded purchase", app)


def _end_team(row, app):
    """Empty the pool of an ended or refunded team purchase and dissolve its team."""
    team = BillingTeam.objects.select_for_update().filter(purchase=row).first()
    if team is None:
        return
    account = TokenAccount.objects.select_for_update().filter(team=team).first()
    if account:  # everything left, restored portions of reversed usage included
        refunded = row.status == "refunded"
        _remove_credits(account, TokenEntry.objects.filter(kind__in=("grant", "purchase", "adjustment")),
            "refund" if refunded else "ended", "refunded purchase" if refunded else "ended team", app)
    team_service.dissolve(team)


def _grant_period(owner, row):
    """Grant the tokens of a subscription period once; they expire with the period."""
    if row.period_start == row.granted_period_start:
        return
    grant_tokens(owner, row.tokens_per_period, expires_at=row.period_end,
                 reference=f"purchase:{row.purchase_id}:{int(row.period_start.timestamp())}",
                 purpose=f"plan:{row.product_id}")
    row.granted_period_start = row.period_start


def _apply_team(row, app):
    if row.status in ("ended", "refunded"):
        _end_team(row, app)
    elif row.status in ENTITLING and not row.refunded_at:
        team = team_service.create_team_for_purchase(row)
        if team and row.tokens_per_period:
            _grant_period(team, row)


def _grant(user, row):
    if row.refunded_at or row.status not in ENTITLING or not row.tokens_per_period:
        return
    if row.kind == "token_package":  # once per reference, no expiry
        credit_purchase(user, row.tokens_per_period, reference=f"purchase:{row.purchase_id}")
    elif row.kind == "personal_monthly":
        _grant_period(user, row)


def apply_purchase(user, app, data):
    """Store one parsed purchase state of ``user`` and apply its effects; returns the row."""
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=user.pk)
        row = CentralPurchase.objects.select_for_update().filter(app=app, purchase_id=data["purchase_id"]).first()
        if row is None:
            row = CentralPurchase(user=user, app=app, purchase_id=data["purchase_id"])
        elif row.user_id != user.pk:
            raise InvalidPurchase("purchase_account_changed")
        stored, incoming = row.remote_updated_at, data["remote_updated_at"]
        if row.refunded_at or (stored and incoming and incoming < stored):
            return row  # a refund is final, and a list fetched before a newer state never overwrites it
        for field in ("product_id", "kind", "status", "period_start", "period_end", "tokens_per_period",
                      "remote_updated_at"):
            setattr(row, field, data[field])
        if row.status == "refunded":
            row.refunded_at = row.refunded_at or timezone.now()
        row.save()  # a team refers to its stored purchase
        if row.kind == "team_monthly":
            _apply_team(row, app)
        elif row.status == "refunded":
            _remove_refunded(user, row.purchase_id, app)
        else:
            _grant(user, row)
        row.save(update_fields=("granted_period_start",))
        return row


def sync_purchases(client=None):
    """Fetch the whole purchase list once and apply each state; one bad item never stops the others."""
    app = getattr(settings, "DCM_BILLING_APP", "")
    counts = {"applied": 0, "ignored": 0, "invalid": 0, "failed": 0, "refused": 0, "unavailable": False}
    try:
        items = (client or CentralPaymentClient()).list_purchases()
    except CentralUnavailable:
        counts["unavailable"] = True
        return counts
    except CentralRefused as exc:
        log.error("Purchase list refused (status %s)", exc.status)
        counts["refused"] = 1
        return counts
    for item in items:
        data = parse_purchase(item)
        if data is None:
            log.error("Purchase item with an invalid shape ignored")
            counts["invalid"] += 1
            continue
        user = _user_for(data["account_ref"]) if data["kind"] in KINDS else None
        if user is None:
            counts["ignored"] += 1
            continue
        try:
            apply_purchase(user, app, data)
        except Exception as exc:
            log.error("Purchase state could not be applied (%s)", type(exc).__name__)
            counts["failed"] += 1
        else:
            counts["applied"] += 1
    return counts


def sync_features(transport=None):
    """Send the declared feature list, also when unchanged; returns success and never raises."""
    try:
        if features_setting_problem():  # an unusable setting would replace the central declaration with a partial list
            log.error("Feature declaration not sent: DCM_BILLING_FEATURES is unusable")
            return False
        if transport is None:
            from django_core_micha.ai_policy.transport import EnrollmentTransport
            transport = EnrollmentTransport()
        transport.put_features(declared_features())
    except Exception:
        log.error("Feature declaration could not be sent")
        return False
    return True
