"""Client path, discovery and static callback compatibility."""

from urllib.parse import parse_qs, urlsplit

import pytest
from rest_framework.test import APIClient

from django_core_micha.assistant.mcp_oauth import MCPError, registered_clients
from .mcp_test_support import (
    CLIENT_ID, REDIRECT_URI, RESOURCE, VERIFIER, authorize_and_issue_token, oauth_request,
)

pytestmark = pytest.mark.django_db
PREFIX = "https://chatgpt.com/connector/oauth/"


@pytest.fixture
def patterns(mcp_setup, settings):
    settings.DCM_ASSISTANT_MCP_CLIENTS[CLIENT_ID]["redirect_uri_patterns"] = [PREFIX]


def test_transport_alias_and_json(mcp_setup):
    _, issued, _ = authorize_and_issue_token(mcp_setup["user"], group_ids=["records"])
    client = APIClient()
    for path in ("/api/mcp", "/api/mcp/"):
        response = client.post(path, {}, format="json", secure=True)
        assert response.status_code == 401
        assert response["WWW-Authenticate"].startswith("Bearer")
        response = client.post(path, {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                               format="json", secure=True,
                               HTTP_AUTHORIZATION="Bearer " + issued["token"])
        assert response.status_code == 200
        assert "result" in response.json()
        response = client.get(path, secure=True, HTTP_ACCEPT="text/html")
        assert response.status_code < 500
        assert response["Content-Type"].startswith("application/json")


def test_discovery_variants(mcp_setup):
    client = APIClient()
    for paths in (
        ("/.well-known/oauth-protected-resource/api/mcp/",
         "/.well-known/oauth-protected-resource/api/mcp", "/.well-known/oauth-protected-resource"),
        ("/.well-known/oauth-authorization-server/api/", "/.well-known/oauth-authorization-server/api",
         "/.well-known/oauth-authorization-server", "/api/.well-known/oauth-authorization-server"),
    ):
        canonical = client.get(paths[0], secure=True).json()
        for path in paths:
            response = client.get(path, secure=True)
            assert response.status_code == 200
            assert response.json() == canonical
    for path in ("/.well-known/openid-configuration", "/.well-known/oauth-protected-resource/other",
                 "/other/.well-known/oauth-authorization-server"):
        assert client.get(path, secure=True).status_code == 404


def _issue(client, redirect_uri, resource):
    params = oauth_request(redirect_uri=redirect_uri, resource=resource)
    assert client.get("/api/mcp/authorize/", params, secure=True).status_code == 200
    response = client.post("/api/mcp/authorize/", {
        **params, "project_id": "project-a", "group_ids": [], "approved": True,
    }, format="json", secure=True)
    assert response.status_code == 302
    return parse_qs(urlsplit(response["Location"]).query)["code"][0]


def _redeem(code, redirect_uri, resource):
    return APIClient().post("/api/mcp/token/", {
        "grant_type": "authorization_code", "client_id": CLIENT_ID, "code": code,
        "redirect_uri": redirect_uri, "code_verifier": VERIFIER, "resource": resource,
    }, content_type="application/x-www-form-urlencoded", secure=True)


@pytest.mark.parametrize("issue_resource", [RESOURCE, RESOURCE.rstrip("/")])
@pytest.mark.parametrize("resource", [RESOURCE, RESOURCE.rstrip("/")])
@pytest.mark.parametrize("redirect", [REDIRECT_URI, PREFIX + "connector_123-ABC"])
def test_resource_and_callbacks(patterns, signed_in_client, issue_resource, resource, redirect):
    code = _issue(signed_in_client, redirect, issue_resource)
    response = _redeem(code, redirect, resource)
    assert response.status_code == 200
    assert response.json()["resource"] == RESOURCE


@pytest.mark.parametrize("redirect", [
    "https://evil.example/connector/oauth/id", "https://chatgpt.com/other/id",
    PREFIX + "id/extra", PREFIX + "id?x=1", PREFIX + "id#fragment",
    PREFIX + "id%2Fextra", "https://user@chatgpt.com/connector/oauth/id",
    PREFIX, PREFIX + "a" * 129,
])
def test_pattern_rejects_unapproved_callbacks(patterns, signed_in_client, redirect):
    response = signed_in_client.get("/api/mcp/authorize/", oauth_request(redirect_uri=redirect), secure=True)
    assert response.status_code == 400


def test_code_binds_exact_callback(patterns, signed_in_client):
    code = _issue(signed_in_client, PREFIX + "first", RESOURCE)
    assert _redeem(code, PREFIX + "second", RESOURCE).status_code == 400


@pytest.mark.parametrize("bad", [
    "http://chatgpt.com/connector/oauth/", "https://chatgpt.com/connector/oauth",
    PREFIX + "?x=1", PREFIX + "#fragment", "https://user@chatgpt.com/connector/oauth/",
    "https://chatgpt.com/connector/%2F/",
])
def test_invalid_pattern_configuration(mcp_setup, settings, bad):
    settings.DCM_ASSISTANT_MCP_CLIENTS[CLIENT_ID]["redirect_uri_patterns"] = [bad]
    with pytest.raises(MCPError):
        registered_clients()


def test_too_many_patterns(mcp_setup, settings):
    settings.DCM_ASSISTANT_MCP_CLIENTS[CLIENT_ID]["redirect_uri_patterns"] = [
        f"https://chatgpt.com/{index}/" for index in range(11)
    ]
    with pytest.raises(MCPError):
        registered_clients()
