"""Private, bounded detector client. Never include payloads in errors."""
import asyncio
import json
import math
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from django.conf import settings


# URL-safe token, 16-128 characters (the detector issues secrets.token_urlsafe(32)).
_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{16,128}")


class MaskingError(ValueError):
    def __init__(self, code="masking_unavailable"):
        self.code = code
        super().__init__(code)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)


class MaskingDetector:
    async def detect(self, text, types):
        try:
            timeout = self._timeout()
            return await asyncio.wait_for(asyncio.to_thread(self._detect, text, types), timeout=timeout)
        except (TimeoutError, TypeError, ValueError):
            raise MaskingError() from None

    @staticmethod
    def _timeout():
        timeout = float(getattr(settings, "DCM_ASSISTANT_MASKING_DETECTOR_TIMEOUT", 5))
        if not math.isfinite(timeout) or not 1 <= timeout <= 30:
            raise MaskingError()
        return timeout

    def _detect(self, text, types, *, challenge=None):
        try:
            from django_core_micha.ai_policy.masking import BASE, CONTEXT

            url = str(getattr(settings, "DCM_ASSISTANT_MASKING_DETECTOR_URL", "")).rstrip("/")
            credential = getattr(settings, "DCM_ASSISTANT_MASKING_DETECTOR_CREDENTIAL", "")
            parsed = urlsplit(url)
            if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
                    or parsed.query or parsed.fragment or not credential):
                raise ValueError()
            timeout = self._timeout()
            if (not isinstance(text, str) or not 1 <= len(text) <= 16384 or len(text.encode("utf-8")) > 65536
                    or not isinstance(types, list) or not types or len(types) > len(BASE | CONTEXT)
                    or any(not isinstance(kind, str) or kind not in BASE | CONTEXT for kind in types)
                    or len(set(types)) != len(types)):
                raise ValueError()
            body = json.dumps({"schema": 1, "text": text, "types": types}, ensure_ascii=False).encode("utf-8")
            if len(body) > 131072:
                raise ValueError()
            headers = {"Authorization": f"Bearer {credential}", "Content-Type": "application/json"}
            if challenge is not None:
                if not isinstance(challenge, str) or not _CHALLENGE.fullmatch(challenge):
                    raise ValueError()
                headers["X-Detector-Challenge"] = challenge
            request = urllib.request.Request(url + "/v1/detect", data=body, method="POST", headers=headers)
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
            with opener.open(request, timeout=timeout) as response:
                if response.status != 200 or response.geturl() != request.full_url:
                    raise ValueError()
                data = response.read(131073)
                if len(data) > 131072:
                    raise ValueError()
            result = json.loads(data)
            from .masking import _validate_spans
            _validate_spans(result, text, types)
            return result
        except Exception:
            raise MaskingError() from None
