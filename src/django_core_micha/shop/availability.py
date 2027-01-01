"""Whether online payment can be offered now."""
from django.conf import settings
from django.core.cache import cache

from django_core_micha.billing.central_payments import CentralRefused, CentralUnavailable
from django_core_micha.billing.config import central_payment_settings

from .config import uses_test_transport
from .transport import shop_client

AVAILABLE = "available"
NOT_CONNECTED = "not_connected"  # not set up
UNAVAILABLE = "unavailable"  # set up, currently not usable
CACHE_SECONDS = 60
TIMEOUT_SECONDS = 3


def availability():
    """One of ``available``, ``not_connected`` and ``unavailable``; the answer is kept for a minute."""
    app = getattr(settings, "DCM_BILLING_APP", "")
    url, token, environment = central_payment_settings()
    if not uses_test_transport() and not (app and url and token and environment):
        return NOT_CONNECTED
    key = f"dcm-shop-availability:{app}:{environment}"
    try:
        kept = cache.get(key)
    except Exception:
        kept = None
    if kept:
        return kept
    try:
        state = shop_client(timeout=TIMEOUT_SECONDS).shop_availability()
    except (CentralRefused, CentralUnavailable):
        state = UNAVAILABLE
    if state not in (AVAILABLE, NOT_CONNECTED, UNAVAILABLE):
        state = UNAVAILABLE
    try:
        cache.set(key, state, CACHE_SECONDS)
    except Exception:
        pass  # without a cache every question goes to BCO, still within the timeout
    return state
