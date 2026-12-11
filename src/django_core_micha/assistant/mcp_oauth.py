"""Static OAuth client registration and deployment-bound MCP discovery."""

import ipaddress
import re
from urllib.parse import urlsplit

from django.conf import settings


AUTHORIZATION_CODE_TTL = 90
ACCESS_TOKEN_TTL = 3600
REFRESH_TOKEN_TTL = 30 * 24 * 60 * 60
MAX_SCOPE_CHOICES = 500
MAX_TOOL_ARGUMENT_BYTES = 32 * 1024
MAX_TOOL_CITATION_BYTES = 64 * 1024
_CLIENT_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z")
_CODE_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43,128}\Z")
_CODE_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}\Z")
_TOOL_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
_SCOPE_KEYS = {"project", "project_id", "scope", "scope_id"}
_GROUP_KEYS = {"group", "group_id", "group_ids", "groups"}


class MCPError(ValueError):
    """Safe, non-sensitive MCP contract error code."""

    def __init__(self, code="invalid_request"):
        self.code = code
        super().__init__(code)


def is_enabled():
    return getattr(settings, "DCM_ASSISTANT_MCP_ENABLED", False) is True


def _https_url(value):
    if not isinstance(value, str) or not value or len(value) > 2048:
        raise MCPError("configuration_error")
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment):
            raise ValueError
        _ = parsed.port
        return parsed
    except (TypeError, ValueError):
        raise MCPError("configuration_error") from None


def _redirect_uri(value):
    if not isinstance(value, str) or not value or len(value) > 2048:
        return False
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in {"https", "http"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None or parsed.fragment):
            return False
        if parsed.scheme == "https":
            return True
        try:
            return parsed.hostname.lower() == "localhost" or ipaddress.ip_address(parsed.hostname).is_loopback
        except ValueError:
            return False
    except (TypeError, ValueError):
        return False


def _redirect_pattern(value):
    try:
        parsed = _https_url(value)
        return (value == parsed.geturl() and not any(c.isspace() for c in value)
                and parsed.path.startswith("/") and parsed.path.endswith("/")
                and not any(c in value for c in ("?", "#", "%", "\\")))
    except MCPError:
        return False


def redirect_allowed(client, uri):
    if uri in client["redirect_uris"]:
        return True
    if not isinstance(uri, str):
        return False
    return any(uri.startswith(prefix) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", uri[len(prefix):])
               for prefix in client["redirect_uri_patterns"])


def resource_matches(value, canonical):
    return isinstance(value, str) and value in (canonical, canonical.rstrip("/"))


def registered_clients():
    raw = getattr(settings, "DCM_ASSISTANT_MCP_CLIENTS", {})
    if not isinstance(raw, dict) or len(raw) > 20:
        raise MCPError("configuration_error")
    result = {}
    for client_id, item in raw.items():
        if (not isinstance(client_id, str) or not _CLIENT_ID.fullmatch(client_id)
                or not isinstance(item, dict) or not {"name", "redirect_uris"} <= set(item)
                or set(item) - {"name", "redirect_uris", "redirect_uri_patterns"}):
            raise MCPError("configuration_error")
        name, redirects = item["name"], item["redirect_uris"]
        patterns = item.get("redirect_uri_patterns", [])
        if (not isinstance(name, str) or not name.strip() or len(name) > 80
                or not isinstance(redirects, (list, tuple)) or not 1 <= len(redirects) <= 10
                or any(not _redirect_uri(uri) for uri in redirects)
                or len(set(redirects)) != len(redirects)
                or not isinstance(patterns, (list, tuple)) or len(patterns) > 10
                or any(not _redirect_pattern(pattern) for pattern in patterns)
                or len(set(patterns)) != len(patterns)):
            raise MCPError("configuration_error")
        result[client_id] = {"name": name.strip(), "redirect_uris": tuple(redirects),
                             "redirect_uri_patterns": tuple(patterns)}
    return result


def configuration():
    if not is_enabled():
        raise MCPError("disabled")
    app_id = getattr(settings, "DCM_AI_POLICY_APP_ID", "")
    environment = getattr(settings, "DCM_AI_POLICY_ENVIRONMENT", "")
    if (not isinstance(app_id, str) or not app_id or len(app_id) > 128
            or not isinstance(environment, str) or not environment or len(environment) > 128):
        raise MCPError("configuration_error")
    issuer = _https_url(getattr(settings, "DCM_ASSISTANT_MCP_ISSUER", ""))
    resource = _https_url(getattr(settings, "DCM_ASSISTANT_MCP_RESOURCE", ""))
    consent = _https_url(getattr(settings, "DCM_ASSISTANT_MCP_CONSENT_URL", ""))
    if (issuer.scheme, issuer.hostname, issuer.port or 443) != (consent.scheme, consent.hostname, consent.port or 443):
        raise MCPError("configuration_error")
    issuer_path = issuer.path.rstrip("/") + "/"
    resource_path = resource.path.rstrip("/") + "/"
    if ((issuer.scheme, issuer.hostname, issuer.port) != (resource.scheme, resource.hostname, resource.port)
            or not resource_path.startswith(issuer_path)):
        raise MCPError("configuration_error")
    clients = registered_clients()
    if not clients:
        raise MCPError("configuration_error")
    return {
        "app_id": app_id,
        "environment": environment,
        "issuer": issuer.geturl().rstrip("/") + "/",
        "resource": resource.geturl().rstrip("/") + "/",
        "consent_url": consent.geturl(),
        "clients": clients,
    }


def client_for(client_id):
    if not isinstance(client_id, str) or not _CLIENT_ID.fullmatch(client_id):
        raise MCPError("invalid_client")
    client = configuration()["clients"].get(client_id)
    if client is None:
        raise MCPError("invalid_client")
    return client


def authorization_metadata():
    config = configuration()
    resource = config["resource"]
    return {
        "issuer": config["issuer"],
        "authorization_endpoint": config["consent_url"],
        "token_endpoint": resource + "token/",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
    }


def resource_metadata():
    config = configuration()
    return {
        "resource": config["resource"],
        "authorization_servers": [config["issuer"]],
        "bearer_methods_supported": ["header"],
    }


def validate_oauth_parameters(params):
    challenge = params.get("code_challenge")
    state = params.get("state")
    if (params.get("response_type") != "code" or params.get("code_challenge_method") != "S256"
            or not isinstance(state, str) or not 1 <= len(state) <= 256
            or any(ord(character) < 0x20 for character in state)
            or not isinstance(challenge, str) or not _CODE_CHALLENGE.fullmatch(challenge)):
        raise MCPError("invalid_request")
    client = client_for(params.get("client_id"))
    if not redirect_allowed(client, params.get("redirect_uri")):
        raise MCPError("invalid_request")
    if not resource_matches(params.get("resource"), configuration()["resource"]):
        raise MCPError("invalid_request")
    return client


def well_known_url(kind, url):
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}/.well-known/{kind}{parsed.path}"
