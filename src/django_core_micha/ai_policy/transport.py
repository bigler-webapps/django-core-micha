"""Small, bounded transport to BCO with an injectable test seam.

The requests are the authenticated ``GET /api/app-config/``, ``PUT /api/app-config/features/`` and
``PUT /api/app-config/ai-usage/``, all with the app's enrollment bearer credential.
"""

import json
import re
import urllib.error
import urllib.request
from urllib.parse import urljoin

from django.conf import settings

MAX_USAGE_REPORT_BYTES = 2 * 1024 * 1024
_REFUSAL_CODE = re.compile(r"[a-z0-9_]{1,64}")


def _transport_error(message="policy_transport_error", *, status=None, code=None):
    """The ``RuntimeError`` of a failed request, with what a log may name: HTTP ``status`` and a short ``code``."""
    error = RuntimeError(message)
    error.status, error.code = status, code or message
    return error


def _refusal_code(response):
    """BCO's ``code`` of a refusal; the body is foreign input, so only a bounded part and an identifier count."""
    try:
        code = json.loads(response.read(4096))["code"]
    except Exception:
        return "http_error"
    return code if isinstance(code, str) and _REFUSAL_CODE.fullmatch(code) else "http_error"


def _failure_code(error):
    if isinstance(getattr(error, "reason", error), TimeoutError):
        return "timeout"
    return "unreachable" if isinstance(error, urllib.error.URLError) else "invalid_response"


def _etag(headers):
    value = headers.get("ETag") if headers is not None else None
    return value if isinstance(value, str) and len(value) <= 256 else ""


class EnrollmentTransport:
    def __init__(self, *, opener=None, timeout=None):
        self.opener = opener or urllib.request.build_opener(_NoRedirect())
        self.timeout = timeout or max(1, min(30, int(getattr(settings, "DCM_AI_POLICY_TIMEOUT", 5))))

    def _url(self, path):
        base = str(getattr(settings, "DCM_AI_POLICY_BASE_URL", "") or "").rstrip("/") + "/"
        if not base.lower().startswith("https://"):
            raise _transport_error("invalid_policy_transport")
        return urljoin(base, path.lstrip("/"))

    def _request(self, method, path, body=None, *, headers=None, with_etag=False, allow_empty=False,
                 max_body_bytes=None):
        """Return the JSON body; with ``with_etag`` return ``(body, etag)`` and ``(None, etag)`` for 304.

        With ``allow_empty`` an empty response body is ``None``.
        """
        credential = getattr(settings, "DCM_AI_POLICY_ENROLLMENT_CREDENTIAL", "") or ""
        if not credential:
            raise _transport_error("policy_not_configured")
        data = None if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        if max_body_bytes is not None and len(data) > max_body_bytes:
            raise _transport_error("policy_request_too_large")
        request = urllib.request.Request(self._url(path), data=data, method=method,
            headers={"Authorization": f"Bearer {credential}", "Accept": "application/json",
                     "User-Agent": "django-core-micha/ai-policy",
                     **({"Content-Type": "application/json"} if data is not None else {}),
                     **(headers or {})})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                if getattr(response, "geturl", lambda: request.full_url)() != request.full_url:
                    raise _transport_error("invalid_policy_redirect")
                body = response.read(1_048_577)
                if len(body) > 1_048_576:
                    raise _transport_error("policy_response_too_large")
                payload = None if allow_empty and not body.strip() else json.loads(body)
                if with_etag:
                    return payload, _etag(getattr(response, "headers", None))
                return payload
        except urllib.error.HTTPError as exc:
            try:
                if with_etag and exc.code == 304:
                    return None, _etag(exc.headers)
                raise _transport_error(status=exc.code, code=_refusal_code(exc)) from exc
            finally:
                exc.close()
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            raise _transport_error(code=_failure_code(exc)) from exc

    def get_config(self, etag=None):
        """GET the app configuration; ``(None, etag)`` when the sent ETag is still current (304)."""
        return self._request("GET", "/api/app-config/", headers={"If-None-Match": etag} if etag else None,
                             with_etag=True)

    def put_features(self, features):
        """PUT the app's declared features ``[{key, label}]``."""
        self._request("PUT", "/api/app-config/features/", {"features": features}, allow_empty=True)

    def put_ai_usage(self, month, accounts):
        """PUT the AI costs of one month ``YYYY-MM`` as ``[{account_ref, cost_usd, free_usd}]``."""
        self._request("PUT", "/api/app-config/ai-usage/", {"month": month, "accounts": accounts},
                      max_body_bytes=MAX_USAGE_REPORT_BYTES)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)
