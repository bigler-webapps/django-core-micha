"""MCP egress masking and fail-closed coverage for protected app results (Standard masking)."""

import json

import pytest
from asgiref.sync import async_to_sync
from rest_framework.test import APIClient

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import disclosure, masking
from django_core_micha.assistant.disclosure import FieldSelection, ProtectedCategory, ProtectedPayload
from django_core_micha.assistant.drivers.base import DriverError, invoke_tool
from django_core_micha.assistant.drivers.claude_cli import ClaudeCliDriver
from django_core_micha.assistant.hooks import ToolSpec, tools_for_chat
from django_core_micha.assistant.models import AssistantChat

from .mcp_test_support import authorize_and_issue_token, catalogue


pytestmark = pytest.mark.django_db(transaction=True)
SYNTHETIC_NAME = "Fictional Person Northstar"


def setup_protected_action(mcp_setup, settings):
    # Standard masking masks the fields the category selects: the summary is free text.
    category = ProtectedCategory("context", {("summary",): "free_text"})
    disclosure._cache.clear()
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"people": category}
    settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = lambda *_: True
    settings.DCM_ASSISTANT_MCP_ACTIONS = ["read_record", "protected_record"]

    def protected_record(_user, _chat, _arguments, _trust_class):
        return ProtectedPayload("people", "release-17", "source-9", {
            "summary": f"Event notes mention {SYNTHETIC_NAME} as the fictional host.",
            "amount": 42,
        }), [{"label": "Protected citation", "reference": SYNTHETIC_NAME}]

    settings.DCM_ASSISTANT_GROUP_CATALOGUE = lambda chat, user: _add_protected(
        catalogue(chat, user)
    )
    settings.DCM_ASSISTANT_TOOL_REGISTRY = [
        *settings.DCM_ASSISTANT_TOOL_REGISTRY,
        ToolSpec("protected_record", "Protected record", "Reads synthetic protected data",
                 {"type": "object"}, protected_record, effect="read"),
    ]
    return category


def _add_protected(groups):
    groups[0]["members"].append({
        "id": "protected-member", "label": "Protected records", "available": True,
        "tools": ["protected_record"], "selectors": [],
    })
    return groups


def _fake_context_detector(monkeypatch):
    async def detect(_detector, text, types):
        assert "person_name" in types
        start = text.find(SYNTHETIC_NAME)
        if start < 0:
            return {"schema": 1, "spans": []}
        return {"schema": 1, "spans": [{
            "start": start, "end": start + len(SYNTHETIC_NAME), "type": "person_name",
        }]}

    monkeypatch.setattr(masking.MaskingDetector, "detect", detect)


def _issue_protected(mcp_setup, settings):
    result, issued, _ = authorize_and_issue_token(
        mcp_setup["user"], group_ids=["records"]
    )
    assert result.status_code == 302
    return issued


def _call_protected(issued, request_id):
    return APIClient().post("/api/mcp/", {
        "jsonrpc": "2.0", "id": request_id, "method": "tools/call",
        "params": {"name": "protected_record", "arguments": {}},
    }, format="json", secure=True, HTTP_AUTHORIZATION=f"Bearer {issued['token']}")


def _replace_protected_tool(settings, handler, masking_rules=()):
    settings.DCM_ASSISTANT_TOOL_REGISTRY = [
        ToolSpec(t.name, t.label, t.description, t.input_schema,
                 handler if t.name == "protected_record" else t.handler, effect=t.effect,
                 masking=masking_rules if t.name == "protected_record" else t.masking)
        for t in settings.DCM_ASSISTANT_TOOL_REGISTRY
    ]


def test_protected_value_is_masked_before_any_mcp_result_surface(mcp_setup, settings, monkeypatch):
    category = setup_protected_action(mcp_setup, settings)
    profile = MaskingProfile(
        "context", 8, 2, {"person_name": True}, True
    )
    monkeypatch.setattr(disclosure, "_profile", lambda _category: (category, profile))
    _fake_context_detector(monkeypatch)
    issued = _issue_protected(mcp_setup, settings)
    response = _call_protected(issued, 1)

    assert response.status_code == 200
    payload = response.json()["result"]
    assert payload["isError"] is False
    assert payload["structuredContent"]["citations"] == []
    assert payload["structuredContent"]["result"]["amount"] == 42
    assert SYNTHETIC_NAME.encode() not in response.content
    assert "[NAME_" in response.content.decode()
    assert SYNTHETIC_NAME not in json.dumps(payload)


@pytest.mark.parametrize("failure", ["missing_profile", "malformed_profile", "revoked_release", "detector_failure"])
def test_protected_failures_return_no_raw_value_in_bytes_or_diagnostics(
        mcp_setup, settings, monkeypatch, caplog, failure):
    category = setup_protected_action(mcp_setup, settings)
    profile = MaskingProfile("context", 8, 2, {"person_name": True}, True)
    if failure == "missing_profile":
        monkeypatch.setattr("django_core_micha.ai_policy.masking.get_masking_profile", lambda _profile: None)
    elif failure == "malformed_profile":
        malformed = MaskingProfile("other", 8, 2, {"person_name": True}, True)
        monkeypatch.setattr("django_core_micha.ai_policy.masking.get_masking_profile",
                            lambda _profile: malformed)
    else:
        monkeypatch.setattr("django_core_micha.ai_policy.masking.get_masking_profile",
                            lambda _profile: profile)
    _fake_context_detector(monkeypatch)
    if failure == "revoked_release":
        settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = lambda *_: False
    if failure == "detector_failure":
        async def detector_failure(_detector, _text, _types):
            raise ValueError("synthetic detector detail")
        monkeypatch.setattr(masking.MaskingDetector, "detect", detector_failure)
    issued = _issue_protected(mcp_setup, settings)

    response = _call_protected(issued, 2)

    assert response.status_code == 200
    assert response.json()["result"]["isError"] is True
    assert SYNTHETIC_NAME.encode() not in response.content
    assert b"synthetic detector detail" not in response.content
    assert SYNTHETIC_NAME not in caplog.text


def test_regular_chat_projection_and_cli_protected_input_behavior_remain_unchanged(
        mcp_setup, settings, monkeypatch):
    category = setup_protected_action(mcp_setup, settings)
    profile = MaskingProfile("context", 8, 2, {"person_name": True}, True)
    monkeypatch.setattr("django_core_micha.ai_policy.masking.get_masking_profile",
                        lambda _profile: profile)
    _fake_context_detector(monkeypatch)
    from django_core_micha.assistant.disclosure import DisclosureSession

    chat = AssistantChat.objects.create(owner=mcp_setup["user"], scope="project-a",
                                        group_grants=["records"])
    tool = next(tool for tool in tools_for_chat(chat) if tool.name == "protected_record")
    content, sources = async_to_sync(invoke_tool)(
        tool, mcp_setup["user"], chat, {}, "cloud",
        disclosure=DisclosureSession(mcp_setup["user"], chat, workload="chat", route="openai_api"),
    )
    assert SYNTHETIC_NAME not in content
    assert sources == []

    import django_core_micha.assistant.drivers.claude_cli as claude_cli
    monkeypatch.setattr(claude_cli.shutil, "which", lambda *_: pytest.fail("CLI launched"))
    protected = ProtectedPayload("people", "release-17", "source-9", SYNTHETIC_NAME)

    async def run_cli():
        return [event async for event in ClaudeCliDriver().stream(prompt=protected)]

    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(run_cli)()


def test_revocation_during_protected_processing_suppresses_the_result(
        mcp_setup, settings, monkeypatch):
    from django.utils import timezone
    from django_core_micha.assistant.models import MCPConnection

    category = setup_protected_action(mcp_setup, settings)
    profile = MaskingProfile("context", 8, 2, {"person_name": True}, True)
    monkeypatch.setattr("django_core_micha.ai_policy.masking.get_masking_profile",
                        lambda _profile: profile)
    _fake_context_detector(monkeypatch)
    issued = _issue_protected(mcp_setup, settings)
    connection = issued["connection"]

    def revoke_while_processing(_user, _chat, _arguments, _trust_class):
        MCPConnection.objects.filter(pk=connection.pk).update(revoked_at=timezone.now())
        return ProtectedPayload("people", "release-17", "source-9", {
            "summary": f"Event notes mention {SYNTHETIC_NAME}.",
        }), [{"label": "Private", "reference": SYNTHETIC_NAME}]

    _replace_protected_tool(settings, revoke_while_processing)
    response = _call_protected(issued, 3)

    assert response.status_code == 200
    assert response.json()["result"]["isError"] is True
    assert SYNTHETIC_NAME.encode() not in response.content


def test_selected_citation_field_of_an_unwrapped_result_is_masked(mcp_setup, settings, monkeypatch):
    category = setup_protected_action(mcp_setup, settings)
    profile = MaskingProfile('context', 8, 2, {'person_name': True}, True)
    monkeypatch.setattr(disclosure, '_profile', lambda _category: (category, profile))
    _fake_context_detector(monkeypatch)

    def plain(_user, _chat, _arguments, _trust_class):
        return 'Ordinary content', [{'note': f'Meeting with {SYNTHETIC_NAME}.'}]
    _replace_protected_tool(settings, plain,
                            (FieldSelection("people", sources={("*", "note"): "free_text"}),))
    issued = _issue_protected(mcp_setup, settings)
    response = _call_protected(issued, 5)
    assert response.json()['result']['isError'] is False
    assert SYNTHETIC_NAME.encode() not in response.content
    assert b'[NAME_' in response.content


def test_missing_profile_of_a_selected_field_fails_closed(mcp_setup, settings):
    issued = authorize_and_issue_token(mcp_setup['user'], group_ids=['records'])[1]
    # The selection names a category the app never declared: no profile, so nothing is disclosed.
    settings.DCM_ASSISTANT_MCP_ACTIONS = ['read_record']
    settings.DCM_ASSISTANT_TOOL_REGISTRY = [
        ToolSpec('read_record', 'Read record', 'Reads synthetic records', {'type': 'object'},
                 lambda *_: ({'note': 'synthetic'}, []), effect='read',
                 masking=(FieldSelection('undeclared', content={('note',): 'free_text'}),))
    ]
    response = APIClient().post('/api/mcp/', {
        'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call',
        'params': {'name': 'read_record', 'arguments': {}},
    }, format='json', secure=True, HTTP_AUTHORIZATION=f"Bearer {issued['token']}")
    assert response.json()['result']['isError'] is True
    assert b'synthetic' not in response.content


@pytest.mark.parametrize("shape", ["dict", "nested_list", "string"])
def test_selected_native_tool_content_is_masked_before_response_serialization(
        mcp_setup, settings, monkeypatch, shape):
    setup_protected_action(mcp_setup, settings)
    rules = {
        "dict": {("contact",): "email", ("note",): "free_text"},
        "nested_list": {("*", "items", "*", "contact"): "email", ("*", "items", "*", "note"): "free_text"},
        "string": {(): "free_text"},
    }[shape]
    category = ProtectedCategory("context")
    profile = MaskingProfile("context", 8, 2, {"person_name": True, "email": True}, True)
    monkeypatch.setattr(disclosure, "_profile", lambda _category: (category, profile))
    email = "fictional.person@example.test"

    async def detect(_detector, text, types):
        spans = []
        for value, kind in ((SYNTHETIC_NAME, "person_name"), (email, "email")):
            if kind == "email" and shape != "string":
                continue
            start = text.find(value)
            if start >= 0:
                spans.append({"start": start, "end": start + len(value), "type": kind})
        return {"schema": 1, "spans": spans}

    monkeypatch.setattr(masking.MaskingDetector, "detect", detect)
    values = {
        "dict": {"contact": email, "note": SYNTHETIC_NAME},
        "nested_list": [{"items": [{"contact": email, "note": SYNTHETIC_NAME}]}],
        "string": f"Contact {email}, hosted by {SYNTHETIC_NAME}.",
    }

    def plain(*_args):
        return values[shape], [{"email": email, "note": SYNTHETIC_NAME}]

    _replace_protected_tool(settings, plain, (FieldSelection(
        "people", content=rules, sources={("*", "email"): "email", ("*", "note"): "free_text"}),))
    issued = _issue_protected(mcp_setup, settings)
    response = _call_protected(issued, 7)
    assert response.json()["result"]["isError"] is False
    assert email.encode() not in response.content
    assert SYNTHETIC_NAME.encode() not in response.content
    assert b"[MASKED]" in response.content
    assert b"[NAME_" in response.content
