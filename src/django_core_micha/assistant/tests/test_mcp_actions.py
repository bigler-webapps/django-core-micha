"""MCP action listing, scope binding, fresh-consent, revocation and live-right checks."""

import json

from asgiref.sync import async_to_sync
import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from django_core_micha.assistant.drivers.base import invoke_tool
from django_core_micha.assistant.hooks import ToolSpec, tools_for_chat
from django_core_micha.assistant.models import AssistantChat
from django_core_micha.assistant.models import MCPConnection

from .mcp_test_support import (
    CLIENT_ID,
    REDIRECT_URI,
    authorize_and_issue_token,
    catalogue,
)


pytestmark = pytest.mark.django_db(transaction=True)


def mcp_request(token, method, params=None, request_id=1):
    client = APIClient()
    return client.post("/api/mcp/", {
        "jsonrpc": "2.0", "id": request_id, "method": method,
        **({"params": params} if params is not None else {}),
    }, format="json", secure=True, HTTP_AUTHORIZATION=f"Bearer {token}")


def issue(mcp_setup, group_ids=("records",)):
    result, issued, _ = authorize_and_issue_token(mcp_setup["user"], group_ids=list(group_ids))
    assert result.status_code == 302
    return issued


def test_mcp_requires_its_bearer_token_and_rejects_browser_sessions(mcp_setup):
    client = APIClient()
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert client.post("/api/mcp/", body, format="json", secure=True).status_code == 401
    assert client.post("/api/mcp/", body, format="json", secure=True,
                       HTTP_AUTHORIZATION="Bearer unrelated-provider-token").status_code == 401

    client.force_login(mcp_setup["user"])
    assert client.post("/api/mcp/", body, format="json", secure=True).status_code == 401
    issued = issue(mcp_setup)
    assert client.post("/api/mcp/", body, format="json",
                       secure=True, HTTP_AUTHORIZATION=f"Bearer {issued['token']}").status_code == 401


def test_list_and_call_are_limited_to_consented_read_groups(mcp_setup):
    issued = issue(mcp_setup, group_ids=("records",))
    listed = mcp_request(issued["token"], "tools/list")

    assert listed.status_code == 200
    assert {item["name"] for item in listed.json()["result"]["tools"]} == {"read_record"}
    assert listed.json()["result"]["tools"][0]["annotations"]["readOnlyHint"] is True

    denied = mcp_request(issued["token"], "tools/call", {
        "name": "restricted_record", "arguments": {},
    }, request_id=2)
    write = mcp_request(issued["token"], "tools/call", {
        "name": "write_record", "arguments": {},
    }, request_id=3)
    assert denied.json()["result"]["isError"] is True
    assert write.json()["result"]["isError"] is True
    assert mcp_setup["calls"] == []


def test_unavailable_write_group_cannot_reclassify_its_action_as_read(mcp_setup, settings):
    def overlapping_catalogue(chat, user):
        groups = catalogue(chat, user)
        groups[0]["members"].append({
            "id": "unsafe-read-alias", "label": "Unsafe alias", "available": True,
            "confirmation": None, "tools": ["write_record"], "selectors": [],
        })
        groups[2]["members"][0]["available"] = False
        groups[2]["members"][0]["unavailable_reason"] = "No write access"
        return groups

    settings.DCM_ASSISTANT_GROUP_CATALOGUE = overlapping_catalogue
    issued = issue(mcp_setup)
    listed = mcp_request(issued["token"], "tools/list")
    call = mcp_request(issued["token"], "tools/call", {
        "name": "write_record", "arguments": {},
    }, request_id=2)

    assert "write_record" not in {tool["name"] for tool in listed.json()["result"]["tools"]}
    assert call.json()["result"]["isError"] is True
    assert mcp_setup["calls"] == []


def test_client_project_identifiers_cannot_change_the_bound_project(mcp_setup):
    issued = issue(mcp_setup)
    denied = mcp_request(issued["token"], "tools/call", {
        "name": "read_record", "arguments": {"project_id": "project-b"},
    })

    assert denied.status_code == 200
    assert denied.json()["result"]["isError"] is True
    assert mcp_setup["calls"] == []

    ungranted_group = mcp_request(issued["token"], "tools/call", {
        "name": "read_record", "arguments": {"group_id": "restricted"},
    }, request_id=4)
    assert ungranted_group.json()["result"]["isError"] is True
    assert mcp_setup["calls"] == []

    ungranted_singular_group = mcp_request(issued["token"], "tools/call", {
        "name": "read_record", "arguments": {"group": "restricted"},
    }, request_id=5)
    assert ungranted_singular_group.json()["result"]["isError"] is True
    assert mcp_setup["calls"] == []

    response = mcp_request(issued["token"], "tools/call", {
        "name": "read_record", "arguments": {},
    }, request_id=2)
    assert response.json()["result"]["structuredContent"]["result"]["project"] == "project-a"
    assert mcp_setup["calls"][0][1] == "project-a"


def test_group_argument_must_be_offered_by_the_called_action(mcp_setup):
    issued = issue(mcp_setup, group_ids=("records", "restricted"))
    denied = mcp_request(issued["token"], "tools/call", {
        "name": "read_record", "arguments": {"group": "restricted"},
    })

    assert denied.json()["result"]["isError"] is True
    assert mcp_setup["calls"] == []


def test_mcp_uses_the_chat_action_handler_and_its_projection(mcp_setup):
    issued = issue(mcp_setup)
    chat = AssistantChat.objects.create(owner=mcp_setup["user"], scope="project-a",
                                        group_grants=["records"])
    chat_tool = next(tool for tool in tools_for_chat(chat) if tool.name == "read_record")
    chat_content, chat_sources = async_to_sync(invoke_tool)(
        chat_tool, mcp_setup["user"], chat, {}, "cloud"
    )
    mcp_setup["calls"].clear()

    response = mcp_request(issued["token"], "tools/call", {
        "name": "read_record", "arguments": {},
    })
    projected = response.json()["result"]
    structured = projected["structuredContent"]["result"]
    mcp_text = projected["content"][0]["text"]
    assert structured == {"project": "project-a", "record": "synthetic"}
    assert json.loads(mcp_text) == structured
    assert chat_content == str(structured)
    assert projected["content"] == [{"type": "text", "text": mcp_text}]
    assert projected["structuredContent"]["citations"] == chat_sources
    assert mcp_setup["calls"] == [("read_record", "project-a", {}, "cloud")]


def test_added_catalogue_action_needs_fresh_approval(mcp_setup, settings):
    issued = issue(mcp_setup)

    def changed_catalogue(chat, user):
        groups = catalogue(chat, user)
        groups[0]["members"].append({
            "id": "record-added-later", "label": "New read action", "available": True,
            "confirmation": None, "tools": ["new_record"], "selectors": [],
        })
        return groups

    settings.DCM_ASSISTANT_GROUP_CATALOGUE = changed_catalogue
    listed = mcp_request(issued["token"], "tools/list")
    called = mcp_request(issued["token"], "tools/call", {
        "name": "new_record", "arguments": {},
    }, request_id=2)

    assert {item["name"] for item in listed.json()["result"]["tools"]} == {"read_record"}
    assert called.json()["result"]["isError"] is True
    assert mcp_setup["calls"] == []


def test_connection_revocation_stale_groups_and_role_loss_take_effect(mcp_setup, settings):
    issued = issue(mcp_setup)
    connection = issued["connection"]
    client = APIClient()
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    headers = {"HTTP_AUTHORIZATION": f"Bearer {issued['token']}"}

    settings.DCM_ASSISTANT_GROUP_CATALOGUE = lambda *_: []
    assert client.post("/api/mcp/", body, format="json", secure=True, **headers).json()["result"]["tools"] == []
    stale_call = mcp_request(issued["token"], "tools/call", {
        "name": "read_record", "arguments": {},
    }, request_id=2)
    assert stale_call.json()["result"]["isError"] is True

    settings.DCM_ASSISTANT_GROUP_CATALOGUE = catalogue
    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda *_: False
    assert client.post("/api/mcp/", body, format="json", secure=True, **headers).status_code == 401
    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda _user, scope: scope == "project-a"
    get_user_model().objects.filter(pk=mcp_setup["user"].pk).update(is_active=False)
    assert client.post("/api/mcp/", body, format="json", secure=True, **headers).status_code == 401
    get_user_model().objects.filter(pk=mcp_setup["user"].pk).update(is_active=True)
    connection.revoked_at = timezone.now()
    connection.save(update_fields=["revoked_at"])
    assert client.post("/api/mcp/", body, format="json", secure=True, **headers).status_code == 401


def test_authority_is_rechecked_after_a_long_running_action(mcp_setup, settings):
    issued = issue(mcp_setup)
    connection = issued["connection"]
    current = next(tool for tool in settings.DCM_ASSISTANT_TOOL_REGISTRY
                   if tool.name == "read_record")

    def revoke_then_return(_user, _chat, _arguments, _trust_class):
        MCPConnection.objects.filter(pk=connection.pk).update(revoked_at=timezone.now())
        return "raw protected work", []

    settings.DCM_ASSISTANT_TOOL_REGISTRY = [
        ToolSpec(tool.name, tool.label, tool.description, tool.input_schema,
                 revoke_then_return if tool.name == current.name else tool.handler)
        for tool in settings.DCM_ASSISTANT_TOOL_REGISTRY
    ]
    response = mcp_request(issued["token"], "tools/call", {
        "name": "read_record", "arguments": {},
    })

    assert response.status_code == 200
    assert response.json()["result"]["isError"] is True
    assert b"raw protected work" not in response.content


def test_user_can_only_list_and_revoke_their_own_connection(mcp_setup):
    first = issue(mcp_setup)
    second_user = get_user_model().objects.create_user(username="mcp-other")
    second_result, second, _ = authorize_and_issue_token(second_user, group_ids=["records"])
    assert second_result.status_code == 302

    first_client = APIClient()
    first_client.force_login(mcp_setup["user"])
    listed = first_client.get("/api/mcp/connections/", secure=True)
    assert [item["id"] for item in listed.json()["connections"]] == [str(first["connection"].pk)]
    attempt = first_client.post(
        f"/api/mcp/connections/{second['connection'].pk}/revoke/", {}, format="json", secure=True
    )
    assert attempt.status_code == 404

    second_client = APIClient()
    second_client.force_login(second_user)
    revoked = second_client.post(
        f"/api/mcp/connections/{second['connection'].pk}/revoke/", {}, format="json", secure=True
    )
    assert revoked.status_code == 200
    still_valid = mcp_request(second["token"], "tools/list")
    assert still_valid.status_code == 401
