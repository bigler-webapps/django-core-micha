"""Delivery of the service worker at `/sw.js` (DCM-PWA-1, F01 to F03).

The file is chosen by `DCM_OFFLINE_SAVING` on every request, so a change of the
setting takes effect at once and does not depend on anything saved on a device:
the browser fetches the worker itself and so receives the switched-off worker
even when the saved app is broken.
"""

from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.http import HttpResponse
from django.views.decorators.http import require_safe

from .conf import offline_saving

WORKER_UNSET = "sw.js"
WORKER_ON = "sw-offline.js"
WORKER_OFF = "sw-offline-off.js"

NO_CACHE = "no-cache, no-store, must-revalidate"


def worker_file_name() -> str:
    saving = offline_saving()
    if saving is True:
        return WORKER_ON
    if saving is False:
        return WORKER_OFF
    return WORKER_UNSET


def _read_worker(name: str) -> bytes | None:
    candidates = []
    if getattr(settings, "WHITENOISE_USE_FINDERS", False):
        found = finders.find(name)
        if found:
            candidates.append(Path(found))
    static_root = getattr(settings, "STATIC_ROOT", None)
    if static_root:
        candidates.append(Path(static_root) / name)
    for path in candidates:
        try:
            if path.is_file():
                return path.read_bytes()
        except OSError:
            continue
    return None


@require_safe
def service_worker(request):
    """Answer `/sw.js` without sign-in and without a cookie; a missing file is a plain 404."""
    content = _read_worker(worker_file_name())
    if content is None:
        response = HttpResponse("Not found", status=404, content_type="text/plain")
    else:
        response = HttpResponse(content, content_type="text/javascript")
        response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = NO_CACHE
    return response
