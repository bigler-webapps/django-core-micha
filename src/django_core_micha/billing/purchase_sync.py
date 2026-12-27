"""Apply the current state of each central purchase; applying the same state again changes nothing."""
import logging
from datetime import timezone as dt_timezone

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache.backends.locmem import LocMemCache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import team_service
from .central_payments import CentralPaymentClient, CentralRefused, CentralUnavailable
from .models import BillingTeam, CentralPurchase, TokenAccount, TokenEntry
from .purchase_catalogue import declared_features, features_setting_problem
from .refunded_credits import remove_credits, remove_refunded
from .services import access_end, credit_purchase, grant_tokens

log = logging.getLogger(__name__)

SUBSCRIPTION_KINDS = ("personal_monthly", "team_monthly")
KINDS = (*SUBSCRIPTION_KINDS, "token_package")
STATUSES = ("pending", "active", "cancel_scheduled", "ended", "refunded")
ENTITLING = CentralPurchase.ENTITLING
_MAX_ID = 200  # the ledger references built from the id must fit their column
_PRICE_FIELDS = ("currency", "amount_minor")  # informational; an unusable value is stored as null
_STATE_FIELDS = ("product_id", "kind", "status", "period_start", "period_end", "tokens_per_period",
                 "remote_updated_at", "renewal_failed_at", *_PRICE_FIELDS)
_REQUEST_SYNC_SECONDS = 10
_REPEAT_SYNCS = 5  # repeats per app in that time, so the repeats of many users stay bounded
_OUTAGE_SLOTS = LocMemCache("dcm-billing-repeat-sync", {})  # per process, for repeats while the shared cache fails


class InvalidPurchase(ValueError):
    pass


def _text(value, limit):
    if not isinstance(value, str) or not value or len(value) > limit or "\x00" in value:
        raise InvalidPurchase("invalid_purchase")  # a NUL would fail the lookup of the whole list
    value.encode()  # so would a lone surrogate; UnicodeEncodeError is a ValueError
    return value


def _time(value):
    if value is None:
        return None
    parsed = parse_datetime(value) if isinstance(value, str) else None  # raises ValueError for impossible dates
    if parsed is None or timezone.is_naive(parsed):
        raise InvalidPurchase("invalid_purchase")
    return parsed


def _info_time(value):
    """A timestamp that is information only: an unusable value is None and never invalidates the purchase."""
    try:
        parsed = _time(value)
        # a date that leaves the calendar in UTC could be neither stored nor read back
        return parsed.astimezone(dt_timezone.utc) if parsed else None
    except (ValueError, OverflowError):
        return None


def _currency(value):
    """A three-letter currency code, else None."""
    return value if isinstance(value, str) and len(value) == 3 and value.isascii() and value.isalpha() else None


def _amount(value):
    """A non-negative amount in minor units that fits its column, else None."""
    return value if type(value) is int and 0 <= value < 2**63 else None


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
    if data["remote_updated_at"] is None:  # without it an older list cannot be told from a newer one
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
    data["currency"] = _currency(item.get("currency"))
    data["amount_minor"] = _amount(item.get("amount_minor"))
    # Only a running subscription can have a failed renewal: an ended or refunded purchase never keeps the value.
    failed = data["kind"] in SUBSCRIPTION_KINDS and data["status"] in ENTITLING
    data["renewal_failed_at"] = _info_time(item.get("renewal_failed_at")) if failed else None
    return data


def _users_for(account_refs):
    """The accounts named by the references, in one query; a reference that names none is left out."""
    model = get_user_model()
    keys = []
    for account_ref in set(account_refs):
        try:
            key = model._meta.pk.to_python(account_ref)
        except (ValidationError, ValueError, OverflowError):
            continue
        if str(key) == account_ref and not (isinstance(key, int) and not -2**63 <= key < 2**63):
            keys.append(key)
    return {str(user.pk): user for user in model.objects.filter(pk__in=keys)}


def _end_team(row, app):
    """Empty the pool of an ended or refunded team purchase and dissolve its team."""
    team = BillingTeam.objects.select_for_update().filter(purchase=row).first()
    if team is None:
        return
    account = TokenAccount.objects.select_for_update().filter(team=team).first()
    if account:  # everything left, restored portions of reversed usage included
        refunded = row.status == "refunded"
        remove_credits(account, TokenEntry.objects.filter(kind__in=("grant", "purchase", "adjustment")),
            "refund" if refunded else "ended", "refunded purchase" if refunded else "ended team", app)
    team_service.dissolve(team)


def _period_reference(row):
    return f"purchase:{row.purchase_id}:{int(row.period_start.timestamp())}"


def _period_expiry(row):
    """A period's tokens live as long as its access; a subscription that is over keeps them to the period's end."""
    return access_end(row.status, row.period_end) or row.period_end


def _grant_period(owner, row):
    """Grant the tokens of a subscription period once."""
    if row.period_start == row.granted_period_start:
        return
    grant_tokens(owner, row.tokens_per_period, expires_at=_period_expiry(row), reference=_period_reference(row),
                 purpose=f"plan:{row.product_id}")
    row.granted_period_start = row.period_start


def _holds_period_grant(row):
    """Whether the current subscription period of ``row`` has been granted."""
    return bool(row.kind in SUBSCRIPTION_KINDS and row.period_start and row.period_end
                and row.period_start == row.granted_period_start)


def _align_expiry(row):
    """Move the expiry of the current period's grant with the state: a cancellation or an end takes the grace away."""
    if not _holds_period_grant(row):
        return
    owner = {"account__team__purchase": row} if row.kind == "team_monthly" else {"account__user_id": row.user_id}
    TokenEntry.objects.filter(kind="grant", reference=_period_reference(row), **owner).update(
        expires_at=_period_expiry(row))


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


def _missing_price_fields(row, data):
    """The price fields the stored row lacks and ``data`` carries: all that a refunded purchase still takes."""
    return [field for field in _PRICE_FIELDS if getattr(row, field) is None and data[field] is not None]


class AccountGone(Exception):
    """The account of a purchase state was deleted meanwhile; its state is ignored."""


def apply_purchase(user, app, data):
    """Store one parsed purchase state of ``user`` and apply its effects; returns the row.

    Raises ``AccountGone`` when the account was deleted since it was looked up: nothing is stored.
    """
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().filter(pk=user.pk).first()
        if user is None:
            raise AccountGone("account_deleted")
        row = CentralPurchase.objects.select_for_update().filter(app=app, purchase_id=data["purchase_id"]).first()
        if row is None:
            row = CentralPurchase(user=user, app=app, purchase_id=data["purchase_id"])
        elif row.user_id != user.pk:
            raise InvalidPurchase("purchase_account_changed")
        stored, incoming = row.remote_updated_at, data["remote_updated_at"]
        if stored and incoming < stored:
            return row  # a list fetched before a newer state never overwrites it
        if row.refunded_at:  # a refund is final; only price details the row never had are added
            missing = _missing_price_fields(row, data)
            if missing:
                for field in missing:
                    setattr(row, field, data[field])
                row.save(update_fields=(*missing, "updated_at"))
            return row
        for field in _STATE_FIELDS:
            setattr(row, field, data[field])
        if row.status == "refunded":
            row.refunded_at = row.refunded_at or timezone.now()
        row.save()  # a team refers to its stored purchase
        if row.kind == "team_monthly":
            _apply_team(row, app)
        elif row.status == "refunded":
            account = TokenAccount.objects.select_for_update().filter(user=user).first()
            if account:  # the remaining tokens of the refunded purchase, restored ones included
                remove_refunded(account, app)
        else:
            _grant(user, row)
        _align_expiry(row)
        row.save(update_fields=("granted_period_start",))
        return row


def _period_grant_due(row):
    """Whether a running, paid subscription period has not been granted yet."""
    return bool(row.kind in SUBSCRIPTION_KINDS and row.status in ENTITLING and row.tokens_per_period
                and row.period_start != row.granted_period_start)


def _needs_nothing(row, data, teams, live_payers):
    """Whether applying ``data`` to the stored ``row`` would change nothing; in doubt it is applied.

    ``teams`` maps a purchase to whether its team is dissolved, ``live_payers`` pay a live team.
    """
    if row is None or str(row.user_id) != data["account_ref"]:
        return False
    if row.remote_updated_at and data["remote_updated_at"] < row.remote_updated_at:
        return True  # apply_purchase keeps the stored state
    if row.refunded_at:
        return not _missing_price_fields(row, data)
    if any(getattr(row, field) != data[field] for field in _STATE_FIELDS):
        return False
    if row.kind == "team_monthly":
        if row.pk not in teams:  # a paid team without one waits while the payer's other team is live
            return row.status not in ENTITLING or row.user_id in live_payers
        if teams[row.pk]:  # dissolved, never revived
            return True
        if row.status in ("ended", "refunded"):
            return False
    return not _period_grant_due(row)


def _misaligned(rows):
    """The keys of the rows whose current period grant has tokens left and not the expiry their state gives.

    One query for any number of rows. A refunded row is left out: nothing is applied to it any more.
    """
    due = {}  # (kind, grant reference, holder of the account) -> row
    for row in rows:
        if _holds_period_grant(row) and not row.refunded_at:
            holder = row.pk if row.kind == "team_monthly" else row.user_id
            due[row.kind, _period_reference(row), holder] = row
    grants = TokenEntry.objects.filter(kind="grant", remaining__gt=0, reference__in=[key[1] for key in due])
    found = set()
    for reference, user_id, team_purchase_id, expires_at in grants.values_list(
            "reference", "account__user_id", "account__team__purchase_id", "expires_at"):
        for key in (("personal_monthly", reference, user_id), ("team_monthly", reference, team_purchase_id)):
            row = due.get(key)
            if row is not None and expires_at != _period_expiry(row):
                found.add(row.pk)
    return found


def _split_unchanged(items, app):
    """The items to apply and those that would change nothing, with the same queries for any number of them."""
    rows = {row.purchase_id: row for row in
            CentralPurchase.objects.filter(app=app, purchase_id__in=[data["purchase_id"] for data in items])}
    team_rows = [row for row in rows.values() if row.kind == "team_monthly"]
    found = BillingTeam.objects.filter(
        Q(purchase__in=team_rows) | Q(payer_id__in=[row.user_id for row in team_rows], dissolved_at__isnull=True)
    ).values_list("purchase_id", "payer_id", "dissolved_at")
    teams, live_payers = {}, set()
    for purchase_id, payer_id, dissolved_at in found:
        teams[purchase_id] = dissolved_at is not None
        if dissolved_at is None:
            live_payers.add(payer_id)
    misaligned = _misaligned(rows.values())
    changed, unchanged = [], []
    for data in items:
        row = rows.get(data["purchase_id"])
        same = _needs_nothing(row, data, teams, live_payers) and row.pk not in misaligned
        (unchanged if same else changed).append(data)
    return changed, unchanged


def _apply_all(items, app, counts, not_applied):
    if not items:
        return
    users = _users_for(data["account_ref"] for data in items)
    for data in items:
        user = users.get(data["account_ref"])
        if user is None:
            counts["ignored"] += 1
            continue
        try:
            apply_purchase(user, app, data)
        except AccountGone:
            counts["ignored"] += 1
        except Exception as exc:
            log.error("Purchase state could not be applied (%s)", type(exc).__name__)
            counts["failed"] += 1
            not_applied.add(data["account_ref"])
        else:
            counts["applied"] += 1


def request_sync_due(app):
    """Whether an attempt poll may run the full sync now: once per app in 10 seconds, shared by all polls.

    A cache failure means no (fail closed); the scheduled run still applies every state.
    """
    from django.core.cache import cache
    try:
        return bool(cache.add(f"dcm-billing-request-sync:{app}", 1, timeout=_REQUEST_SYNC_SECONDS))
    except Exception:
        return False


def _claim(key):
    """Take one repeat slot for 10 seconds; a failing cache is replaced by this process's own count."""
    from django.core.cache import cache
    try:
        if cache.add(key, 1, timeout=_REQUEST_SYNC_SECONDS):
            return True
        if cache.get(key) is not None:  # a cache that hides its errors refuses the add and holds nothing
            return False
    except Exception:
        pass
    return _OUTAGE_SLOTS.add(key, 1, timeout=_REQUEST_SYNC_SECONDS)


def repeat_sync_due(app, user_id):
    """Whether the repeat of an ended checkout may run the full sync now: once per user and 5 times per app in
    10 seconds, apart from the polls' slot, so polling never keeps a repeat waiting.
    """
    prefix = f"dcm-billing-repeat-sync:{app}"
    # The user's slot first: a retry loop must not use up the app's slots.
    return _claim(f"{prefix}:user:{user_id}") and any(_claim(f"{prefix}:{n}") for n in range(_REPEAT_SYNCS))


def sync_for_repeat(app, user):
    """Run the full sync for a repeated checkout; True only when the user's stored state is current now."""
    if not repeat_sync_due(app, user.pk):
        return False
    not_applied = set()
    counts = sync_purchases(not_applied=not_applied)
    return not (counts["unavailable"] or counts["refused"] or str(user.pk) in not_applied)


def sync_purchases(client=None, not_applied=None):
    """Fetch the whole purchase list once and apply each state; one bad item never stops the others.

    An item that would change nothing counts as applied and is not written again. ``not_applied``, a set, receives
    the account references of the items that failed or had an invalid shape.
    """
    not_applied = set() if not_applied is None else not_applied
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
    parsed = []
    for item in items:
        data = parse_purchase(item)
        if data is None:
            log.error("Purchase item with an invalid shape ignored")
            counts["invalid"] += 1
            if isinstance(item, dict) and isinstance(item.get("account_ref"), str):
                not_applied.add(item["account_ref"])
        elif data["kind"] not in KINDS:
            counts["ignored"] += 1
        else:
            parsed.append(data)
    changed, unchanged = _split_unchanged(parsed, app)
    _apply_all(changed, app, counts, not_applied)
    if counts["applied"] and unchanged:  # an applied change can free another purchase, e.g. a waiting team
        changed, unchanged = _split_unchanged(unchanged, app)
        _apply_all(changed, app, counts, not_applied)
    counts["applied"] += len(unchanged)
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
