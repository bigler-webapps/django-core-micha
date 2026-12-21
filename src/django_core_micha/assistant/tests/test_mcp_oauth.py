"""OAuth discovery, exact redirect, PKCE, replay, expiry and environment boundaries."""

from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from .mcp_test_support import (
    CLIENT_ID,
    CONSENT_URL,
    ISSUER,
    RESOURCE,
    REDIRECT_URI,
    VERIFIER,
    authorize_and_issue_token,
    oauth_request,
)


pytestmark = pytest.mark.django_db


def test_oauth_discovery_is_app_scoped_and_mcp_is_opt_in(mcp_setup, settings):
    client = APIClient()
    oauth = client.get("/.well-known/oauth-authorization-server/api/", secure=True)
    resource = client.get("/.well-known/oauth-protected-resource/api/mcp/", secure=True)

    assert oauth.status_code == 200
    assert oauth.json() == {
        "issuer": ISSUER,
        "authorization_endpoint": CONSENT_URL,
        "token_endpoint": RESOURCE + "token/",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
    }
    assert resource.status_code == 200
    assert resource.json() == {
        "resource": RESOURCE,
        "authorization_servers": [ISSUER],
        "bearer_methods_supported": ["header"],
    }

    settings.DCM_ASSISTANT_MCP_ENABLED = False
    assert client.get("/.well-known/oauth-authorization-server/api/", secure=True).status_code == 404
    assert client.get("/.well-known/oauth-protected-resource/api/mcp/", secure=True).status_code == 404


def test_authorization_contract_verifies_client_and_starts_with_no_groups(mcp_setup, signed_in_client):
    response = signed_in_client.get("/api/mcp/authorize/", oauth_request(), secure=True)

    assert response.status_code == 200
    assert response.json()["client"] == {"client_id": CLIENT_ID, "name": "Claude Desktop"}
    assert response.json()["scope_choices"] == [
        {"id": "project-a", "label": "Project A"},
        {"id": "project-b", "label": "Project B"},
    ]
    assert response.json()["selected_group_ids"] == []
    assert "authorization_code" not in response.json()
    assert "access_token" not in response.json()

    groups = signed_in_client.get("/api/mcp/authorize/", oauth_request(project_id="project-a"), secure=True)
    assert [group["id"] for group in groups.json()["selected_scope"]["groups"]] == [
        "records", "restricted", "writes"]
    assert "tools" not in groups.json()["selected_scope"]["groups"][0]["members"][0]
    assert "kind" not in groups.json()["selected_scope"]["groups"][0]
    assert groups.json()["selected_scope"]["offers_proposals"] is True
    assert response.json()["selected_effects"] == ["read"]


def test_authorization_rejects_redirect_mismatch_and_unapproved_client(mcp_setup, signed_in_client):
    wrong_redirect = signed_in_client.get(
        "/api/mcp/authorize/", oauth_request(redirect_uri="https://attacker.example/callback"), secure=True
    )
    unknown_client = signed_in_client.get(
        "/api/mcp/authorize/", oauth_request(client_id="unregistered-client"), secure=True
    )

    assert wrong_redirect.status_code == 400
    assert unknown_client.status_code == 400
    assert "scope_choices" not in wrong_redirect.json()
    assert "scope_choices" not in unknown_client.json()


def test_denial_returns_only_the_registered_callback_and_state(mcp_setup, signed_in_client):
    params = oauth_request()
    denied = signed_in_client.post("/api/mcp/authorize/", {
        **params, "project_id": "project-a", "group_ids": [], "approved": False,
    }, format="json", secure=True)

    assert denied.status_code == 302
    values = parse_qs(urlsplit(denied["Location"]).query)
    assert values == {"error": ["access_denied"], "state": ["browser-state-123"]}
    from django_core_micha.assistant.models import MCPConnection
    assert MCPConnection.objects.count() == 0


def test_authorization_rejects_ineligible_projects_and_unknown_groups(mcp_setup, signed_in_client):
    params = oauth_request()
    no_project = signed_in_client.post("/api/mcp/authorize/", {
        **params, "project_id": "ungranted-project", "group_ids": [], "approved": True,
    }, format="json", secure=True)
    unknown_group = signed_in_client.post("/api/mcp/authorize/", {
        **params, "project_id": "project-a", "group_ids": ["no-such-group"], "approved": True,
    }, format="json", secure=True)

    assert no_project.status_code == 400
    assert unknown_group.status_code == 400


def test_exact_redirect_pkce_and_one_time_code_exchange(mcp_setup):
    user = mcp_setup["user"]
    approval, issued, page = authorize_and_issue_token(user, group_ids=["records"])

    assert approval.status_code == 302, approval.content
    assert page.json()["selected_group_ids"] == []
    callback = urlsplit(approval["Location"])
    assert f"{callback.scheme}://{callback.netloc}{callback.path}" == REDIRECT_URI
    callback_values = parse_qs(callback.query)
    assert callback_values["state"] == ["browser-state-123"]
    assert len(callback_values["code"][0]) >= 40
    assert issued["token_row"].audience == RESOURCE
    assert issued["connection"].environment == "staging"
    assert issued["connection"].group_ids == ["records"]
    assert VERIFIER not in issued["token"]

    client = issued["client"]
    replay = client.post("/api/mcp/token/", {
        "grant_type": "authorization_code",
        "client_id": CLIENT_ID,
        "code": callback_values["code"][0],
        "redirect_uri": REDIRECT_URI,
        "code_verifier": VERIFIER,
        "resource": RESOURCE,
    }, content_type="application/x-www-form-urlencoded", secure=True)
    assert replay.status_code == 400
    assert replay.json()["error"] == "invalid_grant"


def test_approved_empty_grant_stays_empty(mcp_setup):
    _, issued, _ = authorize_and_issue_token(mcp_setup["user"], group_ids=[])
    assert issued["connection"].group_ids == []
    assert issued["connection"].actions == {}


def test_code_expiry_and_invalid_pkce_are_denied(mcp_setup, signed_in_client):
    params = oauth_request()
    signed_in_client.get("/api/mcp/authorize/", params, secure=True)
    approved = signed_in_client.post("/api/mcp/authorize/", {
        **params, "project_id": "project-a", "group_ids": [], "approved": True,
    }, format="json", secure=True)
    code = parse_qs(urlsplit(approved["Location"]).query)["code"][0]

    from django_core_micha.assistant.models import MCPAuthorizationCode
    stored = MCPAuthorizationCode.objects.get()
    stored.expires_at = timezone.now() - timedelta(seconds=1)
    stored.save(update_fields=["expires_at"])
    token_client = APIClient()
    expired = token_client.post("/api/mcp/token/", {
        "grant_type": "authorization_code", "client_id": CLIENT_ID,
        "code": code, "redirect_uri": REDIRECT_URI,
        "code_verifier": VERIFIER, "resource": RESOURCE,
    }, content_type="application/x-www-form-urlencoded", secure=True)
    assert expired.status_code == 400
    assert expired.json()["error"] == "invalid_grant"

    fresh = signed_in_client.post("/api/mcp/authorize/", {
        **params, "project_id": "project-a", "group_ids": [], "approved": True,
    }, format="json", secure=True)
    fresh_code = parse_qs(urlsplit(fresh["Location"]).query)["code"][0]
    invalid_pkce = token_client.post("/api/mcp/token/", {
        "grant_type": "authorization_code", "client_id": CLIENT_ID,
        "code": fresh_code, "redirect_uri": REDIRECT_URI,
        "code_verifier": "wrong-verifier-which-is-long-enough-for-pkce", "resource": RESOURCE,
    }, content_type="application/x-www-form-urlencoded", secure=True)
    assert invalid_pkce.status_code == 400
    assert invalid_pkce.json()["error"] == "invalid_grant"


def test_token_expiry_audience_and_environment_are_rechecked(mcp_setup, settings):
    user = mcp_setup["user"]
    _, issued, _ = authorize_and_issue_token(user, group_ids=["records"])
    headers = {"HTTP_AUTHORIZATION": f"Bearer {issued['token']}"}
    client = APIClient()

    assert client.post("/api/mcp/", {"jsonrpc": "2.0", "id": 1,
        "method": "tools/list"}, format="json", secure=True, **headers).status_code == 200

    settings.DCM_ASSISTANT_MCP_RESOURCE = "https://production.example.test/api/mcp/"
    assert client.post("/api/mcp/", {"jsonrpc": "2.0", "id": 2,
        "method": "tools/list"}, format="json", secure=True, **headers).status_code == 401

    settings.DCM_ASSISTANT_MCP_RESOURCE = RESOURCE
    settings.DCM_AI_POLICY_APP_ID = "other-app"
    assert client.post("/api/mcp/", {"jsonrpc": "2.0", "id": 9,
        "method": "tools/list"}, format="json", secure=True, **headers).status_code == 401

    settings.DCM_AI_POLICY_APP_ID = "cinevia"
    settings.DCM_AI_POLICY_ENVIRONMENT = "production"
    assert client.post("/api/mcp/", {"jsonrpc": "2.0", "id": 3,
        "method": "tools/list"}, format="json", secure=True, **headers).status_code == 401

    settings.DCM_AI_POLICY_ENVIRONMENT = "staging"
    issued["token_row"].expires_at = timezone.now() - timedelta(seconds=1)
    issued["token_row"].save(update_fields=["expires_at"])
    assert client.post("/api/mcp/", {"jsonrpc": "2.0", "id": 4,
        "method": "tools/list"}, format="json", secure=True, **headers).status_code == 401

def test_consent_displays_only_currently_offered_members(mcp_setup, settings, signed_in_client):
    from .mcp_test_support import catalogue

    def mixed(chat, user):
        groups = catalogue(chat, user)
        groups[0]["members"].extend([
            {"id": "not-allowed", "label": "Not allowed", "available": True,
             "tools": ["new_record"], "selectors": []},
            {"id": "propose-alias", "label": "Propose alias", "available": True,
             "tools": ["write_record"], "selectors": []},
            {"id": "unavailable", "label": "Unavailable", "available": False,
             "unavailable_reason": "disabled", "tools": ["restricted_record"], "selectors": []},
        ])
        return groups

    settings.DCM_ASSISTANT_GROUP_CATALOGUE = mixed
    settings.DCM_ASSISTANT_MCP_ACTIONS = ["read_record", "restricted_record", "write_record"]
    response = signed_in_client.get("/api/mcp/authorize/",
                                    oauth_request(project_id="project-a"), secure=True)
    assert response.status_code == 200, response.content
    groups = response.json()["selected_scope"]["groups"]
    assert [member["id"] for member in groups[0]["members"]] == ["record-read", "propose-alias"]
    assert [member["id"] for member in groups[1]["members"]] == ["restricted-read"]
    assert [member["id"] for member in groups[2]["members"]] == ["record-write"]


def test_consent_states_whether_the_project_offers_proposals(mcp_setup, settings, signed_in_client):
    settings.DCM_ASSISTANT_MCP_ACTIONS = ["read_record"]
    response = signed_in_client.get("/api/mcp/authorize/",
                                    oauth_request(project_id="project-a"), secure=True)
    assert response.json()["selected_scope"]["offers_proposals"] is False


def consent(client, **fields):
    return client.post("/api/mcp/authorize/", {
        **oauth_request(), "project_id": "project-a", "group_ids": ["records", "writes"],
        "approved": True, **fields,
    }, format="json", secure=True)


@pytest.mark.parametrize("fields,stored", [
    ({}, ["read"]),
    ({"effects": ["read"]}, ["read"]),
    ({"effects": ["propose"]}, ["propose"]),
    ({"effects": ["propose", "read"]}, ["read", "propose"]),
])
def test_consent_stores_the_chosen_effects_and_defaults_to_read(mcp_setup, signed_in_client, fields, stored):
    from django_core_micha.assistant.models import MCPConnection

    response = consent(signed_in_client, **fields)
    assert response.status_code == 302
    assert MCPConnection.objects.get().effects == stored

    listed = signed_in_client.get("/api/mcp/connections/", secure=True).json()["connections"]
    assert listed[0]["effects"] == stored


@pytest.mark.parametrize("bad", [[], None, "propose", ["write"], ["read", "read"], [1], ["read", "propose", "x"]])
def test_consent_without_a_valid_effect_is_refused(mcp_setup, signed_in_client, bad):
    from django_core_micha.assistant.models import MCPConnection

    response = consent(signed_in_client, effects=bad)
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_request"
    assert not MCPConnection.objects.exists()


def form_consent(client, effects=()):
    from urllib.parse import urlencode

    fields = [*oauth_request().items(), ("project_id", "project-a"),
              ("group_ids", "records"), ("group_ids", "writes"), ("approved", "true"),
              *[("effects", value) for value in effects]]
    return client.post("/api/mcp/authorize/", urlencode(fields),
                       content_type="application/x-www-form-urlencoded", secure=True)


@pytest.mark.parametrize("effects,stored", [
    ((), ["read"]),
    (("read",), ["read"]),
    (("read", "propose"), ["read", "propose"]),
    (("propose",), ["propose"]),
])
def test_form_encoded_consent_stores_the_chosen_effects(mcp_setup, signed_in_client, effects, stored):
    from django_core_micha.assistant.models import MCPConnection

    response = form_consent(signed_in_client, effects)
    assert response.status_code == 302
    assert MCPConnection.objects.get().effects == stored


@pytest.mark.parametrize("bad", ["", "write"])
def test_form_encoded_consent_with_an_empty_or_unknown_effect_is_refused(mcp_setup, signed_in_client, bad):
    from django_core_micha.assistant.models import MCPConnection

    response = form_consent(signed_in_client, (bad,))
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_request"
    assert not MCPConnection.objects.exists()


@pytest.mark.parametrize("field,bad", [
    ("client_id", "wrong-client"),
    ("redirect_uri", "https://wrong.example/callback"),
    ("resource", "https://wrong.example/api/mcp/"),
])
def test_bad_token_parameters_burn_authorization_code(mcp_setup, signed_in_client, field, bad):
    approved = signed_in_client.post("/api/mcp/authorize/", {
        **oauth_request(), "project_id": "project-a", "group_ids": [], "approved": True,
    }, format="json", secure=True)
    code = parse_qs(urlsplit(approved["Location"]).query)["code"][0]
    data = {"grant_type": "authorization_code", "client_id": CLIENT_ID, "code": code,
            "redirect_uri": REDIRECT_URI, "code_verifier": VERIFIER, "resource": RESOURCE}
    client = APIClient()
    for params in ({**data, field: bad}, data):
        response = client.post("/api/mcp/token/", params,
                               content_type="application/x-www-form-urlencoded", secure=True)
        assert response.status_code == 400
        assert response.json()["error"] == "invalid_grant"


@pytest.mark.parametrize("remove_client", [False, True])
def test_removed_callback_or_client_refuses_redemption(mcp_setup, settings, signed_in_client, remove_client):
    approved = signed_in_client.post("/api/mcp/authorize/", {
        **oauth_request(), "project_id": "project-a", "group_ids": [], "approved": True,
    }, format="json", secure=True)
    code = parse_qs(urlsplit(approved["Location"]).query)["code"][0]
    if remove_client:
        settings.DCM_ASSISTANT_MCP_CLIENTS = {
            "other-client": {"name": "Other", "redirect_uris": [REDIRECT_URI]}
        }
    else:
        settings.DCM_ASSISTANT_MCP_CLIENTS = {
            CLIENT_ID: {"name": "Claude Desktop", "redirect_uris": ["https://claude.ai/other"]}
        }
    response = APIClient().post("/api/mcp/token/", {
        "grant_type": "authorization_code", "client_id": CLIENT_ID, "code": code,
        "redirect_uri": REDIRECT_URI, "code_verifier": VERIFIER, "resource": RESOURCE,
    }, content_type="application/x-www-form-urlencoded", secure=True)
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_grant"
