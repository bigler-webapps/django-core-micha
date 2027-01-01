"""The regular run: pending payments, the list of changes, and every reaction still due."""
import logging
from datetime import datetime, timedelta, timezone as dt_timezone

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from django_core_micha.billing.central_payments import CentralRefused, CentralUnavailable

from .config import current_environment
from .models import ShopPayment, ShopSyncState
from .reactions import run_due
from .states import apply_state, expire_if_interrupted, parse_state, parse_time
from .transport import shop_client

log = logging.getLogger(__name__)

OVERLAP = timedelta(minutes=10)
EPOCH = datetime(1970, 1, 1, tzinfo=dt_timezone.utc)


def _apply(pk, remote, *, from_list=False):
    with transaction.atomic():
        apply_state(ShopPayment.objects.select_for_update().get(pk=pk), remote, from_list=from_list)


def _expire_interrupted(environment, counts):
    rows = ShopPayment.objects.filter(environment=environment, state=ShopPayment.OPEN, url="")
    for pk in rows.values_list("pk", flat=True):
        with transaction.atomic():
            # skip_locked: a start that is still running holds its row
            row = ShopPayment.objects.select_for_update(skip_locked=True).filter(pk=pk).first()
            if row and expire_if_interrupted(row):
                counts["expired"] += 1


def _check_pending(client, environment, counts):
    rows = ShopPayment.objects.filter(
        Q(state=ShopPayment.PROCESSING) | Q(state=ShopPayment.OPEN) & ~Q(url=""), environment=environment)
    for pk, reference in list(rows.values_list("pk", "reference")):
        try:
            ShopPayment.objects.filter(pk=pk).update(asked_at=timezone.now())
            remote = parse_state(client.shop_payment_status(reference), reference)
            if remote is None:
                log.error("Shop payment %s: state with an invalid shape", pk)
                counts["invalid"] += 1
                continue
            _apply(pk, remote)
            counts["checked"] += 1
        except CentralUnavailable:
            counts["unavailable"] = True
        except CentralRefused as exc:
            log.error("Shop payment %s: state refused (status %s)", pk, exc.status)
            counts["refused"] += 1
        except Exception as exc:
            log.error("Shop payment %s: state could not be applied (%s)", pk, type(exc).__name__)
            counts["failed"] += 1


def _store_unknown(item, remote, environment, counts):
    """A payment BCO holds and the app does not, as after a restore of its database."""
    if remote.status != "paid":
        return
    if environment != "production":  # these databases lose orders with every restore
        log.warning("Unknown paid shop payment in %s ignored", environment)
        return
    label = item.get("label")
    if not isinstance(label, str) or "\x00" in label:
        raise ValueError("invalid_label")
    _, created = ShopPayment.objects.get_or_create(reference=remote.reference, defaults={
        "order_key": None, "order_number": label[:40], "environment": environment, "amount": remote.amount,
        "language": "", "state": ShopPayment.PAID, "paid_at": remote.paid_at,
        "refunded_amount": remote.refunded_amount, "disputed": remote.disputed})
    counts["unknown"] += created


def _store_change(item, environment, counts):
    """Store one entry of the list; False when it has to be read again."""
    try:
        remote = parse_state(item)
        if remote is None:
            log.error("Shop list entry with an invalid shape")
            counts["invalid"] += 1
            return False
        row = ShopPayment.objects.filter(reference=remote.reference).first()
        if row is None:
            _store_unknown(item, remote, environment, counts)
        elif row.environment == environment:
            _apply(row.pk, remote, from_list=True)
    except Exception as exc:
        log.error("Shop list entry could not be stored (%s)", type(exc).__name__)
        counts["failed"] += 1
        return False
    return True


def _changed_at(item):
    try:
        return parse_time(item.get("updated_at"))
    except (AttributeError, ValueError):
        return None


def _advance(environment, until):
    ShopSyncState.objects.filter(
        Q(read_until__isnull=True) | Q(read_until__lt=until), environment=environment).update(read_until=until)


def _read_changes(client, environment, counts):
    """Refunds and disputes come from here. The time read so far advances only past stored changes."""
    state, _ = ShopSyncState.objects.get_or_create(environment=environment)
    since = (state.read_until - OVERLAP if state.read_until else EPOCH).isoformat()
    cursor, cursors = None, set()
    latest = blocked = None
    stuck = False  # an entry without a usable time: nothing after it counts as read
    while True:
        try:
            page = client.list_shop_payments(updated_since=since, cursor=cursor)
        except CentralUnavailable:
            counts["unavailable"] = True
            return
        except CentralRefused as exc:
            log.error("Shop list refused (status %s)", exc.status)
            counts["refused"] += 1
            return
        items, cursor = page.get("payments"), page.get("next")
        if not isinstance(items, list):
            log.error("Shop list with an invalid shape")
            counts["invalid"] += 1
            return
        for item in items:
            changed = _changed_at(item)
            if _store_change(item, environment, counts) and changed:
                latest = max(latest or changed, changed)
            elif changed:
                blocked = min(blocked or changed, changed)
            else:
                stuck = True
        if latest and not stuck:
            _advance(environment, min(latest, blocked or latest))
        if cursor is None or cursor == "":
            return
        if not isinstance(cursor, str) or cursor in cursors:
            log.error("Shop list with an unusable cursor")
            counts["invalid"] += 1
            return
        cursors.add(cursor)


def sync_payments():
    """Bring this environment's payments up to date; one failing payment never stops the others."""
    client, environment = shop_client(), current_environment()
    counts = {"checked": 0, "expired": 0, "unknown": 0, "invalid": 0, "failed": 0, "refused": 0,
              "reactions_failed": 0, "unavailable": False}
    _expire_interrupted(environment, counts)
    _check_pending(client, environment, counts)
    _read_changes(client, environment, counts)
    due = ShopPayment.objects.filter(ShopPayment.reaction_due_filter(), environment=environment)
    for pk in list(due.order_by("pk").values_list("pk", flat=True)):
        counts["reactions_failed"] += run_due(pk)
    return counts
