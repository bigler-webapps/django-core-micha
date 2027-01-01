"""Fixtures of local and test environments: a payment with a given reference, order and state."""
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

from .config import current_environment, is_test_env
from .models import ShopPayment
from .transport import fake_payment_url


def create_test_payment(reference, order_key, state, *, amount="10.00", order_number=None, language="de"):
    """Create or overwrite the payment with ``reference``; the reactions run with the next regular run."""
    if not is_test_env():
        raise ImproperlyConfigured("Test payments are forbidden outside local/test")
    if state not in ShopPayment.STATES:
        raise ValueError("unknown_state")
    now = timezone.now()
    row, _ = ShopPayment.objects.update_or_create(reference=reference, defaults={
        "order_key": str(order_key), "order_number": order_number or str(order_key)[:40],
        "environment": current_environment(), "amount": int(Decimal(str(amount)).scaleb(2)),
        "language": language, "state": state, "url": fake_payment_url(reference),
        "expires_at": now + timedelta(minutes=30), "paid_at": now if state == ShopPayment.PAID else None})
    return row
