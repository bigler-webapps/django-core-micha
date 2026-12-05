"""Install the shared client-address identity for DRF stock throttles."""
from __future__ import annotations

from django_core_micha.auth.client_ip import resolve_client_ip


def install_stock_throttle_identity() -> None:
    """Make DRF's inherited throttle identity use the shared resolver.

    Patching ``BaseThrottle`` deliberately preserves a throttle class's own
    ``get_ident`` override while covering DRF's stock throttle classes and
    custom ``SimpleRateThrottle`` subclasses that inherit the default.
    """
    try:
        from rest_framework.throttling import BaseThrottle
    except ImportError:
        return

    if getattr(BaseThrottle, "_dcm_client_identity_installed", False):
        return

    def get_ident(self, request):
        return resolve_client_ip(request) or "unknown"

    BaseThrottle.get_ident = get_ident
    BaseThrottle._dcm_client_identity_installed = True
