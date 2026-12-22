"""Start a central checkout for a catalogue product."""
import secrets

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .central_payments import CentralPaymentClient, CentralRefused, CentralUnavailable
from .effective import require_purchase_permission
from .models import CentralPurchase, CheckoutAttempt
from .purchase_catalogue import entry

CURRENCIES = ("chf", "usd", "eur")
SELLABLE = ("personal_monthly", "token_package")
BLOCKING = ("pending", "active", "cancel_scheduled")
PASS_THROUGH = (400, 404, 409, 422)  # business refusals of the central service shown to the user


class PurchaseCheckoutError(Exception):
    def __init__(self, code, status=400):
        self.code = code
        self.status = status
        super().__init__(code)


def new_attempt_reference(locale):
    """An unguessable attempt reference; it carries the selected locale when there is one."""
    token = secrets.token_urlsafe(24)
    return f"v1-{locale}-{token}" if locale is not None else token


def _product(product_id, currency):
    product = entry(product_id) if isinstance(product_id, str) else None
    limit = CheckoutAttempt._meta.get_field("plan_key").max_length
    if (product is None or product["kind"] not in SELLABLE or len(product_id) > limit
            or product["prices"].get(currency) is None):
        raise PurchaseCheckoutError("unknown_product", 400)
    return product


def start_checkout(user, product_id, currency, locale=None):
    """Return ``{"url": ...}`` of a new checkout or raise ``PurchaseCheckoutError``."""
    if currency not in CURRENCIES:
        raise PurchaseCheckoutError("invalid_currency", 400)
    product = _product(product_id, currency)
    app = getattr(settings, "DCM_BILLING_APP", "")
    try:
        require_purchase_permission(app=app, user=user)
    except PermissionDenied:
        raise PurchaseCheckoutError("purchase_not_allowed", 403) from None
    if product["kind"] == "personal_monthly" and CentralPurchase.objects.filter(
            user=user, app=app, kind="personal_monthly", status__in=BLOCKING).exists():
        raise PurchaseCheckoutError("already_subscribed", 409)
    reference = new_attempt_reference(locale)
    attempt = CheckoutAttempt.objects.create(reference=reference, user=user, app=app, plan_key=product_id,
        context="app", idempotency_key=reference, stripe_price_id="")
    try:
        result = CentralPaymentClient(app).create_checkout({"purchase_ref": reference, "product_id": product_id,
            "account_ref": str(user.pk), "currency": currency, "locale": locale, "return_context": "app"})
    except CentralRefused as exc:
        if exc.status not in PASS_THROUGH:  # the app's own credential or rate limit is no business of the user
            raise PurchaseCheckoutError("payments_unavailable", 502) from None
        raise PurchaseCheckoutError(exc.code, exc.status) from None
    except CentralUnavailable:
        raise PurchaseCheckoutError("payments_unavailable", 502) from None
    provider_ref, url, expires = (result.get(key) for key in ("provider_ref", "url", "expires_at"))
    try:
        expires_at = parse_datetime(expires) if isinstance(expires, str) else None
    except ValueError:
        expires_at = None
    if (not isinstance(provider_ref, str) or not provider_ref or len(provider_ref) > 255
            or not isinstance(url, str) or not url or expires_at is None or timezone.is_naive(expires_at)):
        raise PurchaseCheckoutError("payments_unavailable", 502)
    attempt.stripe_session_id = provider_ref
    attempt.stripe_checkout_url = url
    attempt.expires_at = expires_at
    attempt.save(update_fields=("stripe_session_id", "stripe_checkout_url", "expires_at", "updated_at"))
    return {"url": url}
