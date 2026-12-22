"""Shared fixtures for the remote MCP contract tests."""

import base64
import hashlib
import runpy
from types import ModuleType
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.urls import include, path
from rest_framework.test import APIClient

from django_core_micha.assistant.hooks import ToolSpec
from django_core_micha.assistant.models import MCPAccessToken, MCPConnection


from django_core_micha.assistant.mcp_urls import well_known_urlpatterns

ISSUER = "https://staging.example.test/api/"
RESOURCE = "https://staging.example.test/api/mcp/"
CONSENT_URL = "https://staging.example.test/mcp/consent/"
CLIENT_ID = "claude-desktop-approved"
REDIRECT_URI = "https://claude.ai/api/mcp/auth_callback"
VERIFIER = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~"


def code_challenge(verifier=VERIFIER):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def catalogue(_chat, _user):
    return [
        {"id": "records", "label": "Records", "members": [
            {"id": "record-read", "label": "Read records", "available": True,
             "tools": ["read_record"], "selectors": []},
        ]},
        {"id": "restricted", "label": "Restricted", "members": [
            {"id": "restricted-read", "label": "Restricted records", "available": True,
             "tools": ["restricted_record"], "selectors": []},
        ]},
        {"id": "writes", "label": "Writes", "members": [
            {"id": "record-write", "label": "Propose records", "available": True,
             "tools": ["write_record"], "selectors": []},
        ]},
    ]


@pytest.fixture
def mcp_setup(settings, monkeypatch):
    """Configure an explicitly enabled staging instance with one registered client."""
    calls = []

    def read_record(user, chat, arguments, trust_class):
        calls.append(("read_record", chat.scope, arguments, trust_class))
        return {"project": chat.scope, "record": "synthetic"}, [
            {"label": "Record", "reference": "record-1"}
        ]

    def new_record(_user, _chat, _arguments, _trust_class):
        calls.append(("new_record",))
        return "new", []

    def restricted_record(_user, _chat, _arguments, _trust_class):
        calls.append(("restricted_record",))
        return "restricted", []

    def write_record(_user, _chat, _arguments, _trust_class):
        calls.append(("write_record",))
        return {"proposal": "created"}, []

    original_post = APIClient.post

    def post(self, path, data=None, format=None, content_type=None, follow=False, **extra):
        # DRF would stringify a dict sent with an explicit content type.
        if isinstance(data, dict) and content_type == "application/x-www-form-urlencoded":
            data = urlencode(data, doseq=True)
        return original_post(self, path, data, format, content_type, follow, **extra)

    monkeypatch.setattr(APIClient, "post", post)
    # Signed-cookie sessions need no sessions app or table in the test settings.
    settings.SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
    settings.MIDDLEWARE = [
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        *settings.MIDDLEWARE,
    ]
    from django_core_micha.assistant.disclosure import ProtectedCategory
    from django_core_micha.ai_policy.masking import MaskingProfile
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"public": ProtectedCategory("public")}
    monkeypatch.setattr("django_core_micha.ai_policy.masking.get_masking_profile",
                        lambda _name: MaskingProfile("public", 1, 1, {}, False))
    settings.DCM_ASSISTANT_MCP_ENABLED = True
    api_patterns = runpy.run_module("django_core_micha.api_urls")["urlpatterns"]
    urlconf = ModuleType("mcp_enabled_test_urls")
    urlconf.urlpatterns = [*well_known_urlpatterns(), path("api/", include(api_patterns))]
    settings.ROOT_URLCONF = urlconf
    settings.DCM_ASSISTANT_MCP_ISSUER = ISSUER
    settings.DCM_ASSISTANT_MCP_RESOURCE = RESOURCE
    settings.DCM_ASSISTANT_MCP_CONSENT_URL = CONSENT_URL
    settings.DCM_ASSISTANT_MCP_CLIENTS = {
        CLIENT_ID: {"name": "Claude Desktop", "redirect_uris": [REDIRECT_URI]}
    }
    settings.DCM_ASSISTANT_MCP_ACTIONS = [
        "read_record", "new_record", "restricted_record", "write_record"
    ]
    settings.DCM_ASSISTANT_MCP_SCOPE_CHOICES = lambda _user: [
        {"id": "project-a", "label": "Project A"},
        {"id": "project-b", "label": "Project B"},
    ]
    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda user, scope: (
        bool(getattr(user, "is_active", False)) and scope in {"project-a", "project-b"}
    )
    settings.DCM_ASSISTANT_GROUP_CATALOGUE = catalogue
    settings.DCM_ASSISTANT_TOOL_REGISTRY = [
        ToolSpec(name, name.replace("_", " ").title(), "Reads app records", {"type": "object"}, handler,
                 effect="propose" if name == "write_record" else "read")
        for name, handler in (
            ("read_record", read_record),
            ("new_record", new_record),
            ("restricted_record", restricted_record),
            ("write_record", write_record),
        )
    ]
    settings.DCM_AI_POLICY_APP_ID = "cinevia"
    settings.DCM_AI_POLICY_ENVIRONMENT = "staging"
    # Masking is Standard only: the MCP workload must be declared ready or every action is refused.
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
        1, "cinevia", "staging", {name: WorkloadMasking(True) for name in ("chat", "completion", "mcp")})

    user = get_user_model().objects.create_user(username="mcp-user", password="test-password")
    return {"user": user, "calls": calls}


def oauth_request(**overrides):
    result = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "state": "browser-state-123",
        "code_challenge": code_challenge(),
        "code_challenge_method": "S256",
        "resource": RESOURCE,
    }
    result.update(overrides)
    return result


def authorize_and_issue_token(user, *, project_id="project-a", group_ids=None,
                              client_id=CLIENT_ID, redirect_uri=REDIRECT_URI,
                              verifier=VERIFIER, effects=None):
    client = APIClient()
    client.force_login(user)
    params = oauth_request(client_id=client_id, redirect_uri=redirect_uri,
                           code_challenge=code_challenge(verifier))
    page = client.get("/api/mcp/authorize/", params, secure=True)
    if page.status_code != 200:
        return page, None, None
    approval = client.post("/api/mcp/authorize/", {
        **params,
        "project_id": project_id,
        "group_ids": list(group_ids or []),
        "approved": True,
        **({} if effects is None else {"effects": effects}),
    }, format="json", secure=True)
    if approval.status_code != 302:
        return approval, None, None
    code = parse_qs(urlsplit(approval["Location"]).query)["code"][0]
    token_client = APIClient()
    token_response = token_client.post("/api/mcp/token/", {
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": code,
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
        "resource": RESOURCE,
    }, content_type="application/x-www-form-urlencoded", secure=True)
    if token_response.status_code != 200:
        return token_response, None, None
    connection = MCPConnection.objects.get(user=user, client_id=client_id)
    token = MCPAccessToken.objects.get(connection=connection)
    # The plaintext is only returned from the token endpoint; it is never persisted.
    raw_token = token_response.json()["access_token"]
    return approval, {"connection": connection, "token": raw_token,
                      "token_row": token, "client": token_client}, page


@pytest.fixture
def signed_in_client(mcp_setup):
    client = APIClient()
    client.force_login(mcp_setup["user"])
    return client
