from django.core.cache import cache
from django.test import RequestFactory
from rest_framework.request import Request
from rest_framework.throttling import (
    AnonRateThrottle,
    ScopedRateThrottle,
    SimpleRateThrottle,
    UserRateThrottle,
)


factory = RequestFactory()


def _request(**meta):
    headers = {"REMOTE_ADDR": "198.51.100.7", **meta}
    return Request(factory.get("/", **headers))


class TinyAnonThrottle(AnonRateThrottle):
    THROTTLE_RATES = {"anon": "2/min"}


class TinyUserThrottle(UserRateThrottle):
    THROTTLE_RATES = {"user": "2/min"}


class TinyScopedThrottle(ScopedRateThrottle):
    THROTTLE_RATES = {"probe": "2/min"}


class TinySimpleThrottle(SimpleRateThrottle):
    scope = "simple"
    THROTTLE_RATES = {"simple": "2/min"}

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class CustomIdentityThrottle(TinySimpleThrottle):
    def get_ident(self, request):
        return "custom-identity"


class ProbeView:
    throttle_scope = "probe"


def _assert_rotating_forwarded_for_does_not_reset(throttle, view=None):
    cache.clear()
    first = _request(
        HTTP_CF_CONNECTING_IP="203.0.113.30",
        HTTP_X_FORWARDED_FOR="192.0.2.1",
    )
    rotated = _request(
        HTTP_CF_CONNECTING_IP="203.0.113.30",
        HTTP_X_FORWARDED_FOR="192.0.2.2",
    )

    assert throttle.allow_request(first, view)
    assert throttle.allow_request(rotated, view)
    assert not throttle.allow_request(
        _request(
            HTTP_CF_CONNECTING_IP="203.0.113.30",
            HTTP_X_FORWARDED_FOR="192.0.2.3",
        ),
        view,
    )


def test_stock_throttles_use_cloudflare_address_when_forwarded_for_rotates():
    _assert_rotating_forwarded_for_does_not_reset(TinyAnonThrottle())
    _assert_rotating_forwarded_for_does_not_reset(TinyUserThrottle())
    _assert_rotating_forwarded_for_does_not_reset(TinyScopedThrottle(), ProbeView())
    _assert_rotating_forwarded_for_does_not_reset(TinySimpleThrottle())


def test_stock_throttles_fall_back_to_remote_address():
    cache.clear()
    first = _request(REMOTE_ADDR="198.51.100.12", HTTP_X_FORWARDED_FOR="192.0.2.1")
    rotated = _request(REMOTE_ADDR="198.51.100.12", HTTP_X_FORWARDED_FOR="192.0.2.2")
    throttle = TinyAnonThrottle()

    assert throttle.allow_request(first, view=None)
    assert throttle.allow_request(rotated, view=None)
    assert throttle.get_ident(rotated) == "198.51.100.12"


def test_throttle_with_its_own_identity_is_unchanged():
    assert CustomIdentityThrottle().get_ident(_request()) == "custom-identity"
