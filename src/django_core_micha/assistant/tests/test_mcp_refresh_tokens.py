"""OAuth refresh rotation, replay and access boundaries."""
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit
import pytest
from django.utils import timezone
from rest_framework.test import APIClient
from django_core_micha.assistant.mcp_actions import digest_credential
from django_core_micha.assistant.models import MCPRefreshToken
from .mcp_test_support import CLIENT_ID, REDIRECT_URI, RESOURCE, VERIFIER, oauth_request

pytestmark = pytest.mark.django_db(transaction=True)


def exchange(client):
    approval = client.post("/api/mcp/authorize/", {**oauth_request(), "project_id": "project-a", "group_ids": ["records"], "approved": True}, format="json", secure=True)
    code = parse_qs(urlsplit(approval["Location"]).query)["code"][0]
    return APIClient().post("/api/mcp/token/", {"grant_type": "authorization_code", "client_id": CLIENT_ID, "code": code, "redirect_uri": REDIRECT_URI, "code_verifier": VERIFIER, "resource": RESOURCE}, content_type="application/x-www-form-urlencoded", secure=True).json()


def refresh(token, **kwargs):
    data = {"grant_type": "refresh_token", "client_id": CLIENT_ID, "refresh_token": token, **kwargs}
    return APIClient().post("/api/mcp/token/", data, content_type="application/x-www-form-urlencoded", secure=True)


def test_exchange_rotation_replay_and_digest(mcp_setup, signed_in_client):
    first = exchange(signed_in_client)
    assert first["expires_in"] == 3600
    raw = first["refresh_token"]
    row = MCPRefreshToken.objects.get()
    assert row.token_digest == digest_credential(raw) and raw not in str(list(MCPRefreshToken.objects.values()))
    second = refresh(raw).json()
    assert second["access_token"] != first["access_token"] and second["refresh_token"] != raw
    row.refresh_from_db()
    assert row.consumed_at is not None
    bearer = {"HTTP_AUTHORIZATION": "Bearer " + second["access_token"]}
    listed = APIClient().post("/api/mcp/", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, format="json", secure=True, **bearer)
    assert "result" in listed.json()
    third = refresh(second["refresh_token"]).json()
    assert third["refresh_token"] not in {raw, second["refresh_token"]}
    assert refresh(raw).json()["error"] == "invalid_grant"
    assert refresh(third["refresh_token"]).json()["error"] == "invalid_grant"
    assert row.connection.revoked_at is None


def test_refusals_and_metadata(mcp_setup, signed_in_client, settings):
    first = exchange(signed_in_client)
    raw = first["refresh_token"]
    assert APIClient().get("/.well-known/oauth-authorization-server/api/", secure=True).json()["grant_types_supported"] == ["authorization_code", "refresh_token"]
    assert refresh("a" * 43).json()["error"] == "invalid_grant"
    assert refresh(raw, client_id="other").json()["error"] == "invalid_grant"
    assert refresh(raw, resource="https://other.example/").json()["error"] == "invalid_grant"
    row = MCPRefreshToken.objects.get()
    row.expires_at = timezone.now() - timedelta(seconds=1)
    row.save(update_fields=["expires_at"])
    assert refresh(raw).json()["error"] == "invalid_grant"
    row.expires_at = timezone.now() + timedelta(days=1)
    row.save(update_fields=["expires_at"])
    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda user, scope: False
    assert refresh(raw).json()["error"] == "invalid_grant"
    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda user, scope: True
    row.connection.revoked_at = timezone.now()
    row.connection.save(update_fields=["revoked_at"])
    assert refresh(raw).json()["error"] == "invalid_grant"
