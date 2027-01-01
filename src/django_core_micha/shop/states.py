"""What BCO reports about a payment, and how it changes the stored row. The row is locked by the caller."""
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import ShopPayment

log = logging.getLogger(__name__)

REMOTE_STATES = ("open", "processing", "paid", "expired")
INTERRUPTED_AFTER = timedelta(minutes=10)


@dataclass(frozen=True)
class RemoteState:
    reference: str
    status: str
    amount: int
    refunded_amount: int
    disputed: bool
    paid_at: datetime | None
    expires_at: datetime | None
    url: str | None


def parse_time(value):
    """An aware time from an ISO timestamp; raises ``ValueError`` for anything else."""
    parsed = parse_datetime(value) if isinstance(value, str) else None
    if parsed is None or timezone.is_naive(parsed):
        raise ValueError("invalid_time")
    return parsed


def parse_state(item, reference=None):
    """The validated state of one answer of the contract, or ``None``."""
    if not isinstance(item, dict):
        return None
    ref, status, url = item.get("payment_ref"), item.get("status"), item.get("url")
    amount, refunded = item.get("amount"), item.get("refunded_amount")
    if (not isinstance(ref, str) or not 0 < len(ref) <= 128 or "\x00" in ref or (reference and ref != reference)
            or status not in REMOTE_STATES or not isinstance(item.get("disputed"), bool)
            or any(type(value) is not int or not 0 <= value < 2**63 for value in (amount, refunded))
            or not (url is None or isinstance(url, str) and "\x00" not in url)):
        return None
    try:
        paid_at, expires_at = (None if item.get(key) is None else parse_time(item[key])
                               for key in ("paid_at", "expires_at"))
    except ValueError:
        return None
    return RemoteState(ref, status, amount, refunded, item["disputed"], paid_at, expires_at, url)


def apply_state(row, remote, *, from_list=False):
    """Store what BCO reports. Paid stays paid, an ended payment stays ended and processing never returns to open;
    the address is not taken over, only the start of a payment hands it to the app.

    Refunds and disputes come from the list of changes. Another answer may be older than the stored row, so it
    sets them only while the payment is pending.
    """
    if from_list or row.state in ShopPayment.PENDING:
        row.refunded_amount, row.disputed = remote.refunded_amount, remote.disputed
    if row.state in ShopPayment.ENDED:
        if remote.status == "paid" and row.late_money_at is None:
            row.late_money_at = timezone.now()
            log.error("Money reported for an ended shop payment %s; it is not processed", row.pk)
    elif row.state == ShopPayment.PAID:
        row.paid_at = row.paid_at or remote.paid_at
    elif remote.status == "paid":
        if remote.amount == row.amount:
            row.state, row.paid_at = ShopPayment.PAID, remote.paid_at or timezone.now()
        else:
            row.state = ShopPayment.PROCESSING  # the order stays unpaid, its page is finished
            if row.mismatched_at is None:
                row.mismatched_at = timezone.now()
                log.error("Shop payment %s: BCO reports %s Rappen paid, expected %s; the order stays unpaid",
                          row.pk, remote.amount, row.amount)
    else:
        if not (row.state == ShopPayment.PROCESSING and remote.status == "open"):
            row.state = remote.status
        row.expires_at = remote.expires_at or row.expires_at
    row.save()


def is_interrupted(row):
    """An opening whose address the app never received, older than a start can still be running."""
    return row.state == ShopPayment.OPEN and not row.url and row.created_at <= timezone.now() - INTERRUPTED_AFTER


def expire_if_interrupted(row):
    if not is_interrupted(row):
        return False
    row.state = ShopPayment.EXPIRED
    row.save()
    return True
