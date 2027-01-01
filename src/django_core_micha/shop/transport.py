"""Who answers for BCO: the central client, or the double of local and test environments."""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from django_core_micha.billing.central_payments import CentralPaymentClient, CentralRefused

from .config import uses_test_transport
from .models import ShopPayment


def fake_payment_url(reference):
    """The payment page of the double: an address on the app's own host."""
    origin = getattr(settings, "PUBLIC_ORIGIN", "") or ""
    return f"{origin.rstrip('/')}/shop-test-payment?payment={reference}"


def _time(value):
    return value.isoformat() if value else None


class FakeShopCentral:
    """Available; opens a page on the app's own host; answers every state from the stored payment."""

    def _answer(self, row, **changes):
        status = "expired" if row.state == ShopPayment.CANCELLED else row.state
        answer = {"payment_ref": row.reference, "status": status, "amount": row.amount,
                  "refunded_amount": row.refunded_amount, "disputed": row.disputed, "paid_at": _time(row.paid_at),
                  "expires_at": _time(row.expires_at), "url": row.url or None, **changes}
        if answer["status"] != "open":
            answer["url"] = None
        return answer

    def _row(self, reference):
        row = ShopPayment.objects.filter(reference=reference).first()
        if row is None:
            raise CentralRefused("not_found", 404)
        return row

    def create_shop_payment(self, payload):
        row = self._row(payload["payment_ref"])
        if row.state != ShopPayment.OPEN:
            return self._answer(row)
        return self._answer(row, url=fake_payment_url(row.reference),
                            expires_at=_time(timezone.now() + timedelta(minutes=30)))

    def shop_payment_status(self, payment_ref):
        return self._answer(self._row(payment_ref))

    def expire_shop_payment(self, payment_ref):
        row = self._row(payment_ref)
        return self._answer(row, **({"status": "expired", "url": None} if row.state == ShopPayment.OPEN else {}))

    def list_shop_payments(self, updated_since=None, cursor=None):
        return {"payments": [], "next": None}

    def shop_availability(self):
        return "available"


def shop_client(timeout=10):
    """Raises ``ImproperlyConfigured`` when the double is switched on outside local and test."""
    if uses_test_transport():
        return FakeShopCentral()
    return CentralPaymentClient(timeout=timeout)
