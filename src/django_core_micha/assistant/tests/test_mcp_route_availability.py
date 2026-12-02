"""MCP routes are selected when an application's URLconf loads."""

import runpy
from types import ModuleType
from uuid import UUID

import pytest
from django.apps import apps
from django.urls import NoReverseMatch, Resolver404, include, path, resolve, reverse

from django_core_micha.assistant.mcp_urls import well_known_urlpatterns


ROUTES = [
    ("assistant-mcp", "/api/mcp/", None),
    ("assistant-mcp-authorize", "/api/mcp/authorize/", None),
    ("assistant-mcp-token", "/api/mcp/token/", None),
    ("assistant-mcp-connections", "/api/mcp/connections/", None),
    ("assistant-mcp-revoke-connection", "/api/mcp/connections/12345678-1234-5678-1234-567812345678/revoke/",
     {"connection_id": UUID("12345678-1234-5678-1234-567812345678")}),
    ("assistant-mcp-oauth-discovery", "/.well-known/oauth-authorization-server/api/",
     {"metadata_path": "/api/"}),
    ("assistant-mcp-resource-discovery", "/.well-known/oauth-protected-resource/api/mcp/",
     {"metadata_path": "/api/mcp/"}),
]


def make_urlconf():
    api_patterns = runpy.run_module("django_core_micha.api_urls")["urlpatterns"]
    urlconf = ModuleType("mcp_route_availability_test_urls")
    urlconf.urlpatterns = [*well_known_urlpatterns(), path("api/", include(api_patterns))]
    return urlconf


@pytest.mark.parametrize("setting_present", [True, False])
def test_disabled_mcp_has_no_routes(settings, setting_present):
    assert apps.is_installed("django_core_micha.assistant")
    if setting_present:
        settings.DCM_ASSISTANT_MCP_ENABLED = False
    elif hasattr(settings, "DCM_ASSISTANT_MCP_ENABLED"):
        del settings.DCM_ASSISTANT_MCP_ENABLED
    if not setting_present:
        assert not hasattr(settings, "DCM_ASSISTANT_MCP_ENABLED")
    assert well_known_urlpatterns() == []
    urlconf = make_urlconf()
    for name, _, kwargs in ROUTES:
        with pytest.raises(NoReverseMatch):
            reverse(name, urlconf=urlconf, kwargs=kwargs)
    with pytest.raises(Resolver404):
        resolve("/api/mcp/token/", urlconf=urlconf)


def test_enabled_mcp_routes_resolve(settings):
    settings.DCM_ASSISTANT_MCP_ENABLED = True
    urlconf = make_urlconf()
    for name, url, kwargs in ROUTES:
        assert reverse(name, urlconf=urlconf, kwargs=kwargs) == url
        assert resolve(url, urlconf=urlconf).url_name == name
