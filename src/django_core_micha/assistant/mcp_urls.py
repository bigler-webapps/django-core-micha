from django.conf import settings
from django.urls import path, re_path

from .mcp_protocol import MCPTransportView
from .mcp_views import (
    MCPAuthorizationView,
    MCPDiscoveryView,
    MCPConnectionsView,
    MCPProtectedResourceDiscoveryView,
    MCPRevokeConnectionView,
    MCPTokenView,
)


urlpatterns = [
    path("", MCPTransportView.as_view(), name="assistant-mcp"),
    path("authorize/", MCPAuthorizationView.as_view(), name="assistant-mcp-authorize"),
    path("token/", MCPTokenView.as_view(), name="assistant-mcp-token"),
    path("connections/", MCPConnectionsView.as_view(), name="assistant-mcp-connections"),
    path("connections/<uuid:connection_id>/revoke/", MCPRevokeConnectionView.as_view(),
         name="assistant-mcp-revoke-connection"),
]


def well_known_urlpatterns():
    """Include at the host root, alongside the app API URLconf."""
    if getattr(settings, "DCM_ASSISTANT_MCP_ENABLED", False) is not True:
        return []
    return [
        re_path(r"^(?P<issuer_prefix>.*)/\.well-known/oauth-authorization-server$",
                MCPDiscoveryView.as_view(), name="assistant-mcp-issuer-discovery"),
        re_path(r"^\.well-known/oauth-authorization-server(?P<metadata_path>/.*)?$",
                MCPDiscoveryView.as_view(), name="assistant-mcp-oauth-discovery"),
        re_path(r"^\.well-known/oauth-protected-resource(?P<metadata_path>/.*)?$",
                MCPProtectedResourceDiscoveryView.as_view(), name="assistant-mcp-resource-discovery"),
    ]
