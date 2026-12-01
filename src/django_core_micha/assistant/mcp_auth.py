"""Strict bearer authentication for the remote MCP resource endpoint."""

from django.conf import settings
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .mcp_actions import validate_access_token
from .mcp_oauth import MCPError, is_enabled, resource_metadata, well_known_url


class MCPBearerAuthentication(BaseAuthentication):
    """Accept only this deployment's opaque MCP token, never a session cookie."""

    def authenticate(self, request):
        if not is_enabled():
            return None
        if settings.SESSION_COOKIE_NAME in request.COOKIES:
            raise AuthenticationFailed("MCP bearer authentication required.")
        authorization = request.META.get("HTTP_AUTHORIZATION", "")
        if not authorization:
            return None
        scheme, separator, token = authorization.partition(" ")
        if (scheme.lower() != "bearer" or not separator or not token
                or " " in token or "\t" in token):
            raise AuthenticationFailed("Invalid MCP access token.")
        try:
            token_row, user = validate_access_token(token)
        except MCPError:
            raise AuthenticationFailed("Invalid MCP access token.") from None
        return user, token_row

    def authenticate_header(self, request):
        try:
            metadata = resource_metadata()
            url = well_known_url("oauth-protected-resource", metadata["resource"])
            return f'Bearer resource_metadata="{url}"'
        except MCPError:
            return "Bearer"
