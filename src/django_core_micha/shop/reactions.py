"""The app's reactions. Each runs in a transaction together with the note that it ran, so it takes effect once.

A failing reaction changes nothing and stays due; the app is told its first failure through ``failed``.
"""
import logging

from django.db import transaction
from django.utils import timezone

from .config import current_environment, reactions_object
from .models import ShopPayment

log = logging.getLogger(__name__)

# The order matters: ``refunded`` and ``disputed`` are due only once ``paid`` has run.
SEQUENCE = ("paid", "ended", "refunded", "disputed", "unknown_paid", "late_money")


def is_due(row, name):
    known = row.order_key is not None
    processed = known and row.state == ShopPayment.PAID and row.paid_handled_at is not None
    if name == "paid":
        return known and row.state == ShopPayment.PAID and row.paid_handled_at is None
    if name == "ended":
        return known and row.state in ShopPayment.ENDED and row.ended_handled_at is None
    if name == "refunded":
        return processed and row.refunded_amount != row.refunded_handled_amount
    if name == "disputed":
        return processed and row.disputed and row.disputed_handled_at is None
    if name == "unknown_paid":
        return not known and row.unknown_handled_at is None
    return row.late_money_at is not None and row.late_money_handled_at is None


def _note(name, row):
    """The note on a reaction as ``(field, value)``, read before the app sees the row."""
    if name == "refunded":
        return "refunded_handled_amount", row.refunded_amount
    field = {"paid": "paid_handled_at", "ended": "ended_handled_at", "disputed": "disputed_handled_at",
             "unknown_paid": "unknown_handled_at", "late_money": "late_money_handled_at"}[name]
    return field, timezone.now()


def _locked(pk):
    # A row that another run holds is left to that run.
    return ShopPayment.objects.select_for_update(skip_locked=True).filter(
        pk=pk, environment=current_environment()).first()


def _tell_failure(pk, name):
    try:
        with transaction.atomic():
            row = _locked(pk)
            if row is None or name in row.failures_told:
                return
            told = [*row.failures_told, name]
            reactions_object().failed(row, name)
            row.failures_told = told
            row.save(update_fields=("failures_told", "updated_at"))
    except Exception as exc:
        log.error("Shop failure notice for payment %s failed (%s)", pk, type(exc).__name__)


def run_due(pk):
    """Run every due reaction of one payment; returns how many failed. Never raises for a failing reaction."""
    failed = 0
    for name in SEQUENCE:
        try:
            with transaction.atomic():
                row = _locked(pk)
                if row is None:
                    break
                if not is_due(row, name):
                    continue
                field, value = _note(name, row)
                getattr(reactions_object(), name)(row)
                setattr(row, field, value)
                row.save(update_fields=(field, "updated_at"))
        except Exception as exc:
            log.error("Shop reaction %s for payment %s failed (%s)", name, pk, type(exc).__name__)
            failed += 1
            _tell_failure(pk, name)
    return failed
