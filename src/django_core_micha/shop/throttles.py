"""Limits per visitor of the public payment endpoints, with built-in rates an app can change."""
from rest_framework.settings import api_settings
from rest_framework.throttling import SimpleRateThrottle

from django_core_micha.auth.client_ip import ClientAddressThrottleMixin


class _VisitorThrottle(ClientAddressThrottleMixin, SimpleRateThrottle):
    default_rate = None

    def get_rate(self):
        # Also when an app's own rates lack the scope.
        return (api_settings.DEFAULT_THROTTLE_RATES or {}).get(self.scope) or self.default_rate

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class ShopReadThrottle(_VisitorThrottle):
    scope = "shop_payment_read"
    default_rate = "60/min"


class ShopCancelThrottle(_VisitorThrottle):
    scope = "shop_payment_cancel"
    default_rate = "10/min"
