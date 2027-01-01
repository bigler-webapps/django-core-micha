"""Authenticated client for the central payments v1 API."""
import json
import ipaddress
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings
from .config import central_payment_settings


class CentralUnavailable(Exception):
    """The operation may have succeeded remotely; retry with the same key."""


class CentralRefused(Exception):
    def __init__(self, code, status=400):
        self.code = code
        self.status = status
        super().__init__(code)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http_transport(method, path, json_body, headers, timeout):
    base, _, environment = central_payment_settings()
    parsed = urlsplit(base)
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise CentralUnavailable("invalid payments URL")
    host = parsed.hostname.lower()
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    local_host = loopback or host == "localhost" or host.endswith((".localhost", ".test")) or "." not in host and ":" not in host
    if parsed.scheme != "https" and not (parsed.scheme == "http" and environment in ("local", "test") and local_host):
        raise CentralUnavailable("payments URL requires TLS")
    request = Request(base.rstrip("/") + path, data=json.dumps(json_body).encode() if json_body is not None else None,
                      headers=headers, method=method)
    try:
        with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        try:
            return exc.code, json.load(exc)
        except (ValueError, OSError):
            return exc.code, {}
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        raise CentralUnavailable("payments unavailable") from exc


_transport = _http_transport


def set_transport(fn):
    """Install a transport for tests; None restores the HTTP transport."""
    global _transport
    _transport = fn or _http_transport


class CentralPaymentClient:
    def __init__(self, app=None, timeout=10):
        self.app = app or getattr(settings, "DCM_BILLING_APP", "")
        self.timeout = timeout

    def _call(self, method, path, body=None):
        _, token, environment = central_payment_settings()
        if not self.app or not token or environment not in ("production", "staging", "local", "test"):
            raise CentralUnavailable("payments configuration unavailable")
        # The zone in front of BCO refuses Python's default client name.
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                   "User-Agent": "django-core-micha/billing",
                   "X-BCO-App": self.app, "X-BCO-Environment": environment}
        try:
            status, result = _transport(method, path, body, headers, self.timeout)
        except CentralRefused:
            raise
        except Exception as exc:
            raise CentralUnavailable("payments unavailable") from exc
        if status >= 500 or status < 200:
            raise CentralUnavailable("payments unavailable")
        if 400 <= status < 500:
            code = result.get("code") if isinstance(result, dict) else None
            raise CentralRefused(str(code or "payments_refused"), status)
        if status >= 300 or not isinstance(result, dict):
            raise CentralUnavailable("invalid payments response")
        return result

    def create_checkout(self, attempt_payload):
        return self._call("POST", "/v1/checkouts", attempt_payload)

    def expire_checkout(self, purchase_ref):
        """End an unpaid checkout; ``expired``, ``complete`` (paid) or ``open`` (still payable)."""
        return self._call("POST", "/v1/checkouts/expire", {"purchase_ref": purchase_ref}).get("status")

    def list_purchases(self):
        """The current state of every purchase of this app."""
        purchases = self._call("GET", "/v1/purchases/").get("purchases")
        if not isinstance(purchases, list):
            raise CentralUnavailable("invalid payments response")
        return purchases

    def cancel_purchase(self, purchase_id):
        return self._call("POST", f"/v1/purchases/{quote(purchase_id, safe='')}/cancel", {})

    def resume_purchase(self, purchase_id):
        return self._call("POST", f"/v1/purchases/{quote(purchase_id, safe='')}/resume", {})

    # Payments of an app's own orders (django_core_micha.shop); amounts are integers in Rappen.

    def create_shop_payment(self, payload):
        return self._call("POST", "/v1/shop-payments", payload)

    def shop_payment_status(self, payment_ref):
        return self._call("POST", "/v1/shop-payments/status", {"payment_ref": payment_ref})

    def expire_shop_payment(self, payment_ref):
        return self._call("POST", "/v1/shop-payments/expire", {"payment_ref": payment_ref})

    def list_shop_payments(self, updated_since=None, cursor=None):
        """One page of the changed payments: ``{payments, next}``; ``cursor`` replaces ``updated_since``."""
        query = {"cursor": cursor} if cursor else {"updated_since": updated_since}
        return self._call("GET", f"/v1/shop-payments?{urlencode(query)}")

    def shop_availability(self):
        return self._call("GET", "/v1/shop-payments/availability").get("state")
