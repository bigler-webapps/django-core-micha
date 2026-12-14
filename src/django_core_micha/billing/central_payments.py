"""Authenticated client for the central payments v1 API."""
import json
import ipaddress
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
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

    def _call(self, path, body):
        _, token, environment = central_payment_settings()
        if not self.app or not token or environment not in ("production", "staging", "local", "test"):
            raise CentralUnavailable("payments configuration unavailable")
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                   "X-BCO-App": self.app, "X-BCO-Environment": environment}
        try:
            status, result = _transport("POST", path, body, headers, self.timeout)
        except CentralRefused as exc:
            if path == "/v1/withdrawals" and (exc.status not in (409, 422) or not isinstance(exc.code, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,127}", exc.code)):
                raise CentralUnavailable("withdrawal outcome unknown") from exc
            raise
        except Exception as exc:
            raise CentralUnavailable("payments unavailable") from exc
        if path == "/v1/withdrawals" and 400 <= status < 500:
            code = result.get("code") if isinstance(result, dict) else None
            if status not in (409, 422) or not isinstance(code, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,127}", code):
                raise CentralUnavailable("invalid withdrawal response")
        if status >= 500 or status < 200 or status >= 400 and status < 500 and not isinstance(result, dict):
            if 400 <= status < 500:
                raise CentralRefused("payments_refused", status)
            raise CentralUnavailable("payments unavailable")
        if 400 <= status < 500:
            raise CentralRefused(str(result.get("code") or "payments_refused"), status)
        if status >= 300 or not isinstance(result, dict):
            raise CentralUnavailable("invalid payments response")
        return result

    def create_checkout(self, attempt_payload):
        return self._call("/v1/checkouts", attempt_payload)

    def expire_checkout(self, purchase_ref):
        return self._call("/v1/checkouts/expire", {"purchase_ref": purchase_ref})

    def checkout_status(self, purchase_ref):
        return self._call("/v1/checkouts/status", {"purchase_ref": purchase_ref})

    def portal(self, payer_ref, contract_ref, return_url):
        return self._call("/v1/portal", {"payer_ref": payer_ref, "contract_ref": contract_ref, "return_url": return_url})

    def cancel_at_term_end(self, contract_ref, actor_ref):
        return self._call("/v1/cancellations", {"contract_ref": contract_ref, "actor_ref": actor_ref})

    def withdraw(self, contract_ref, calculation, idempotency_key):
        return self._call("/v1/withdrawals", {"contract_ref": contract_ref, "calculation": calculation, "idempotency_key": idempotency_key})

    def pull(self, cursor, limit):
        return self._call("/v1/deliveries/pull", {"cursor": cursor, "limit": limit})

    def acknowledge(self, results):
        return self._call("/v1/deliveries/acknowledge", {"results": results})
