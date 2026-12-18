"""Small, bounded enrollment transport with an injectable test seam.

The authenticated GET advertises ``X-DCM-Operator-Route-Versions: 1,2``.
Versioned policies carry ``operator_route`` as documented in policy.py.  Their
applied POST contains the opaque integer ``revision`` and integer
``operator_contract_version``; optional ``masking_revision`` is independent.
Legacy applied POSTs contain only their existing revision fields.
"""

import json
import urllib.error
import urllib.request
from urllib.parse import urljoin

from django.conf import settings


class CostPolicyMissing(RuntimeError):
    """BCO answered 404 ``cost_policy_missing``: the Owner has published no cost policy yet."""


def _is_cost_policy_missing(error):
    """True only for a 404 whose small JSON object body carries exactly that code."""
    try:
        if error.code != 404:
            return False
        raw = error.read(4097)
        if len(raw) > 4096:
            return False
        payload = json.loads(raw)
        return isinstance(payload, dict) and payload.get("code") == "cost_policy_missing"
    except Exception:
        return False
    finally:
        try:
            error.close()
        except Exception:
            pass


class EnrollmentTransport:
    def __init__(self, *, opener=None, timeout=None):
        self.opener = opener or urllib.request.build_opener(_NoRedirect())
        self.timeout = timeout or max(1, min(30, int(getattr(settings, "DCM_AI_POLICY_TIMEOUT", 5))))

    def _url(self, path):
        base = str(getattr(settings, "DCM_AI_POLICY_BASE_URL", "") or "").rstrip("/") + "/"
        if not base.lower().startswith("https://"):
            raise RuntimeError("invalid_policy_transport")
        return urljoin(base, path.lstrip("/"))

    def _request(self, method, path, body=None):
        credential = getattr(settings, "DCM_AI_POLICY_ENROLLMENT_CREDENTIAL", "") or ""
        if not credential:
            raise RuntimeError("policy_not_configured")
        data = None if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        request = urllib.request.Request(self._url(path), data=data, method=method,
            headers={"Authorization": f"Bearer {credential}", "Accept": "application/json",
                     "User-Agent": "django-core-micha/ai-policy",
                     "X-DCM-Operator-Route-Versions": "1,2",
                     "X-DCM-Access-Contract-Versions": "1,2",
                     **({"Content-Type": "application/json"} if data is not None else {})})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                if getattr(response, "geturl", lambda: request.full_url)() != request.full_url:
                    raise RuntimeError("invalid_policy_redirect")
                body = response.read(1_048_577)
                if len(body) > 1_048_576:
                    raise RuntimeError("policy_response_too_large")
                return json.loads(body)
        except urllib.error.HTTPError as exc:
            if _is_cost_policy_missing(exc):
                # Fixed message: the original error carries the URL.
                raise CostPolicyMissing("cost_policy_missing") from None
            raise RuntimeError("policy_transport_error") from exc
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError("policy_transport_error") from exc

    def get(self):
        return self._request("GET", "/api/ai-policy/enrollment/")

    def applied(self, revision, masking_revision=None, operator_contract_version=None):
        body = {"revision": revision}
        if masking_revision is not None:
            body["masking_revision"] = masking_revision
        if operator_contract_version is not None:
            body["operator_contract_version"] = operator_contract_version
        return self._request("POST", "/api/ai-policy/enrollment/applied/", body)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)


PolicyTransport = EnrollmentTransport

