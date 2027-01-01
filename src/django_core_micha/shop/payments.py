"""Start, read and take back the payment of an order."""
import secrets
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from django_core_micha.billing.central_payments import CentralRefused, CentralUnavailable

from .config import current_environment, return_context
from .models import ShopPayment
from .reactions import run_due
from .states import apply_state, expire_if_interrupted, parse_state
from .transport import shop_client

MIN_AMOUNT, MAX_AMOUNT = Decimal("0.50"), Decimal("10000.00")
LANGUAGES = ("de", "en", "fr")
ASK_INTERVAL = timedelta(seconds=10)
_BUSINESS_REFUSALS = (400, 409, 422)  # their code is passed on; anything else reads as unavailable


class ShopPaymentError(Exception):
    def __init__(self, code, status=400):
        self.code = code
        self.status = status
        super().__init__(code)


@dataclass(frozen=True)
class StartedPayment:
    reference: str
    status: str
    url: str | None  # the payment page; None unless open


def _unavailable():
    return ShopPaymentError("payments_unavailable", 503)


def _rappen(amount):
    try:
        if isinstance(amount, (bool, float)):
            raise ValueError
        value = Decimal(amount)
        if not value.is_finite() or not MIN_AMOUNT <= value <= MAX_AMOUNT or value != value.quantize(MIN_AMOUNT):
            raise ValueError
    except (InvalidOperation, TypeError, ValueError):
        raise ShopPaymentError("invalid_amount") from None
    return int(value.scaleb(2))


def _text(value, limit, code):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise ShopPaymentError(code)
    return value


def _open(client, row):
    """Ask BCO for the payment page; returns the refusal, after which the payment is expired."""
    row.asked_at = timezone.now()
    refusal = None
    try:
        remote = parse_state(client.create_shop_payment({
            "payment_ref": row.reference, "amount": row.amount, "label": row.order_number,
            "locale": row.language, "return_context": return_context()}), row.reference)
        if remote is None or (remote.status == "open" and not remote.url):
            raise CentralUnavailable("no payment page")
    except CentralRefused as exc:
        refusal = (ShopPaymentError(exc.code, 409) if exc.status in _BUSINESS_REFUSALS else _unavailable())
    except CentralUnavailable:
        refusal = _unavailable()
    if refusal:
        row.state = ShopPayment.EXPIRED
        row.save()
        return refusal
    if remote.status == "open":
        row.url = remote.url
    apply_state(row, remote)
    return None


def start_payment(order_key, amount, order_number, language):
    """Open the payment of an order, or return the one the order has; raises ``ShopPaymentError``.

    Call it after the order is committed: a second call waits for a running one on the stored payment.
    ``amount`` is decimal text (or a ``Decimal``) in CHF.
    """
    client = shop_client()
    rappen = _rappen(amount)
    key = _text(str(order_key) if type(order_key) is int else order_key, 64, "invalid_order_key")
    number = _text(order_number, 40, "invalid_order_number")
    row, _ = ShopPayment.objects.get_or_create(environment=current_environment(), order_key=key, defaults={
        "reference": secrets.token_urlsafe(32), "order_number": number, "amount": rappen,
        "language": language if language in LANGUAGES else "en"})
    refusal, asked = None, False
    with transaction.atomic():
        row = ShopPayment.objects.select_for_update().get(pk=row.pk)
        if row.amount != rappen:
            raise ShopPaymentError("amount_changed", 409)
        if row.state == ShopPayment.OPEN and not row.url:  # new, or an earlier start was interrupted
            refusal, asked = _open(client, row), True
    if asked:
        run_due(row.pk)
    if refusal:
        raise refusal
    return StartedPayment(row.reference, row.state, row.url if row.state == ShopPayment.OPEN else None)


def _claim_question(row):
    """Whether this reader asks BCO now: once per payment in ten seconds, whoever reads."""
    now = timezone.now()
    return ShopPayment.objects.filter(
        Q(asked_at__isnull=True) | Q(asked_at__lt=now - ASK_INTERVAL), pk=row.pk, state__in=ShopPayment.PENDING,
    ).update(asked_at=now) == 1


def _refresh(row):
    client = shop_client()
    try:
        remote = parse_state(client.shop_payment_status(row.reference), row.reference)
    except (CentralRefused, CentralUnavailable):
        remote = None  # the last known state is answered
    with transaction.atomic():
        locked = ShopPayment.objects.select_for_update().get(pk=row.pk)
        if not expire_if_interrupted(locked) and remote:
            apply_state(locked, remote)
    run_due(row.pk)


def read_payment(reference):
    """The payment with ``reference`` in its current state, or ``None``."""
    row = ShopPayment.objects.filter(reference=reference).first()
    if row is None or row.environment != current_environment() or not _claim_question(row):
        return row
    _refresh(row)
    return ShopPayment.objects.get(pk=row.pk)


def cancel_payment(reference):
    """Take back an unpaid payment; ``None`` when unknown. It is cancelled only when BCO answers ``expired``."""
    row = ShopPayment.objects.filter(reference=reference).first()
    if row is None or row.state in ShopPayment.ENDED:
        return row
    if row.environment != current_environment():
        raise _unavailable()
    client = shop_client()
    with transaction.atomic():  # the lock keeps other runs from storing the expiry before it reads cancelled
        row = ShopPayment.objects.select_for_update().get(pk=row.pk)
        if row.state in ShopPayment.ENDED:
            return row
        try:
            remote = parse_state(client.expire_shop_payment(row.reference), row.reference)
        except (CentralRefused, CentralUnavailable):
            raise _unavailable() from None
        if remote is None or remote.status == "open":
            raise _unavailable()
        row.asked_at = timezone.now()
        if remote.status == "expired" and row.state in ShopPayment.PENDING:
            row.state = ShopPayment.CANCELLED
            row.save()
        else:
            apply_state(row, remote)
    run_due(row.pk)
    return ShopPayment.objects.get(pk=row.pk)


def unprocessed_payments():
    """The payments of this environment that are paid and whose ``paid`` reaction has not run."""
    return ShopPayment.objects.filter(environment=current_environment(), state=ShopPayment.PAID,
                                      order_key__isnull=False, paid_handled_at__isnull=True)
