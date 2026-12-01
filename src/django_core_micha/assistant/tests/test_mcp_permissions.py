"""Backend permission inventory for the browser and bearer-only MCP routes."""

import pytest
from django.urls import resolve
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny, IsAuthenticated

from django_core_micha.assistant.mcp_auth import MCPBearerAuthentication
from django_core_micha.assistant.mcp_views import (
    MCPAuthorizationView,
    MCPConnectionsView,
    MCPDiscoveryView,
    MCPProtectedResourceDiscoveryView,
    MCPRevokeConnectionView,
    MCPTokenView,
)
from django_core_micha.assistant.mcp_protocol import MCPTransportView


pytestmark = pytest.mark.django_db


def test_mcp_routes_have_explicit_permissions_and_authentication_classes(mcp_setup):
    expected = {
        "/.well-known/oauth-authorization-server/api/": MCPDiscoveryView,
        "/.well-known/oauth-protected-resource/api/mcp/": MCPProtectedResourceDiscoveryView,
        "/api/mcp/authorize/": MCPAuthorizationView,
        "/api/mcp/token/": MCPTokenView,
        "/api/mcp/connections/": MCPConnectionsView,
        f"/api/mcp/connections/{'0' * 8}-{'0' * 4}-{'0' * 4}-{'0' * 4}-{'0' * 12}/revoke/": MCPRevokeConnectionView,
        "/api/mcp/": MCPTransportView,
    }
    for path, view in expected.items():
        assert resolve(path).func.view_class is view
        assert view.permission_classes

    assert MCPDiscoveryView.permission_classes == [AllowAny]
    assert MCPProtectedResourceDiscoveryView.permission_classes == [AllowAny]
    assert MCPTokenView.authentication_classes == []
    assert MCPTokenView.permission_classes == [AllowAny]
    assert MCPAuthorizationView.authentication_classes == [SessionAuthentication]
    assert MCPAuthorizationView.permission_classes == [IsAuthenticated]
    assert MCPConnectionsView.authentication_classes == [SessionAuthentication]
    assert MCPConnectionsView.permission_classes == [IsAuthenticated]
    assert MCPRevokeConnectionView.authentication_classes == [SessionAuthentication]
    assert MCPRevokeConnectionView.permission_classes == [IsAuthenticated]
    assert MCPTransportView.authentication_classes == [MCPBearerAuthentication]
    assert MCPTransportView.permission_classes == [IsAuthenticated]
