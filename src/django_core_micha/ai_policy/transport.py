"""Small, bounded transport to BCO with an injectable test seam.

The requests are the authenticated ``GET /api/app-config/`` and ``PUT /api/app-config/features/``, both with
the app's enrollment bearer credential.
"""

import json
import urllib.error
import urllib.request
from urllib.parse import urljoin

from django.conf import settings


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
            raise RuntimeError("invalid_policy_transport")
        return urljoin(base, path.lstrip("/"))

    def _request(self, method, path, body=None, *, headers=None, with_etag=False, allow_empty=False):
        """Return the JSON body; with ``with_etag`` return ``(body, etag)`` and ``(None, etag)`` for 304.

        With ``allow_empty`` an empty response body is ``None``.
        """
        credential = getattr(settings, "DCM_AI_POLICY_ENROLLMENT_CREDENTIAL", "") or ""
        if not credential:
            raise RuntimeError("policy_not_configured")
        data = None if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(self._url(path), data=data, method=method,
            headers={"Authorization": f"Bearer {credential}", "Accept": "application/json",
                     "User-Agent": "django-core-micha/ai-policy",
                     **({"Content-Type": "application/json"} if data is not None else {}),
                     **(headers or {})})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                if getattr(response, "geturl", lambda: request.full_url)() != request.full_url:
                    raise RuntimeError("invalid_policy_redirect")
                body = response.read(1_048_577)
                if len(body) > 1_048_576:
                    raise RuntimeError("policy_response_too_large")
                payload = None if allow_empty and not body.strip() else json.loads(body)
                if with_etag:
                    return payload, _etag(getattr(response, "headers", None))
                return payload
        except urllib.error.HTTPError as exc:
            try:
                if with_etag and exc.code == 304:
                    return None, _etag(exc.headers)
                raise RuntimeError("policy_transport_error") from exc
            finally:
                exc.close()
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError("policy_transport_error") from exc

    def get_config(self, etag=None):
        """GET the app configuration; ``(None, etag)`` when the sent ETag is still current (304)."""
        return self._request("GET", "/api/app-config/", headers={"If-None-Match": etag} if etag else None,
                             with_etag=True)

    def put_features(self, features):
        """PUT the app's declared features ``[{key, label}]``."""
        self._request("PUT", "/api/app-config/features/", {"features": features}, allow_empty=True)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)
