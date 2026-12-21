"""MCP field-selection egress coverage using the real JSON-RPC transport."""
import json
from types import SimpleNamespace

import pytest
from asgiref.sync import async_to_sync
from rest_framework.test import APIClient

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import disclosure, masking_selected
from django_core_micha.assistant.disclosure import FieldSelection, ProtectedCategory
from django_core_micha.assistant.hooks import ToolSpec, _validate_tool_registry
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.mcp_service import _mask_egress
from django_core_micha.assistant.masking_contract import FIELD_SELECTION, LEGACY

from .mcp_test_support import REDIRECT_URI, authorize_and_issue_token, catalogue


pytestmark = pytest.mark.django_db(transaction=True)
NAME = "Synthetic Northstar"
EMAIL = "northstar@example.test"


class _Disclosure:
    active = False

    async def prepare(self, value):
        return value


def test_absent_selection_skips_profile(settings, monkeypatch):
    settings.DCM_ASSISTANT_MASKING_CONTRACT = FIELD_SELECTION
    def missing(_):
        raise ValueError("missing profile")
    monkeypatch.setattr(disclosure, "_profile", missing)
    tool = SimpleNamespace(masking=(FieldSelection("missing", content={("note",): "free_text"}),))
    assert async_to_sync(_mask_egress)({"other": NAME}, _Disclosure(), tool) == {"other": NAME}
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(_mask_egress)({"note": NAME}, _Disclosure(), tool)


@pytest.mark.parametrize("surface", ["content", "sources"])
def test_overlapping_selections_refused_by_registry_and_egress(settings, surface):
    settings.DCM_ASSISTANT_MASKING_CONTRACT = FIELD_SELECTION
    selections = (FieldSelection("one", **{surface: {("rows", "*", "note"): "email"}}),
                  FieldSelection("two", **{surface: {("rows", "0"): "free_text"}}))
    tool = ToolSpec("read", "Read", "Read", {"type": "object"}, lambda *_: None, masking=selections, effect="read")
    with pytest.raises(ValueError, match="invalid_tool_registry"):
        _validate_tool_registry([tool])
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(_mask_egress)({"rows": []}, _Disclosure(), tool, surface)


def test_unselected_json_is_byte_identical(mcp_setup, settings):
    settings.DCM_ASSISTANT_MASKING_CONTRACT = FIELD_SELECTION
    raw = '{"note":"Synthetic Northstar","n":1}'
    _tool(settings, lambda *_: (raw, []))
    assert async_to_sync(_mask_egress)(raw, _Disclosure()) == raw
    response = _call(_issued(mcp_setup))
    assert response.json()["result"]["content"][0]["text"] == raw


def _tool(settings, handler, masking=()):
    settings.DCM_ASSISTANT_MCP_ACTIONS = ["read_record"]
    settings.DCM_ASSISTANT_TOOL_REGISTRY = [
        ToolSpec("read_record", "Read record", "Reads synthetic records", {"type": "object"},
                 handler, masking=masking, effect="read"),
    ]


def _call(issued, name="read_record"):
    return APIClient().post("/api/mcp/", {
        "jsonrpc": "2.0", "id": 91, "method": "tools/call",
        "params": {"name": name, "arguments": {}},
    }, format="json", secure=True, HTTP_AUTHORIZATION=f"Bearer {issued['token']}")


def _issued(mcp_setup):
    response, issued, _ = authorize_and_issue_token(mcp_setup["user"], group_ids=["records"])
    assert response.status_code == 302
    return issued


def _recording_detector(monkeypatch):
    calls = []

    async def detect(_detector, text, types):
        calls.append((text, types))
        spans, start = [], 0
        while (index := text.find(NAME, start)) >= 0:
            spans.append({"start": index, "end": index + len(NAME), "type": "person_name"})
            start = index + len(NAME)
        return {"schema": 1, "spans": spans}

    monkeypatch.setattr(masking_selected.MaskingDetector, "detect", detect)
    return calls


def _profiles(monkeypatch, profile):
    category = ProtectedCategory("context")
    monkeypatch.setattr(disclosure, "_profile", lambda _category: (category, profile))


def test_explicit_empty_selection_uses_no_profile_or_detector(mcp_setup, settings, monkeypatch):
    settings.DCM_ASSISTANT_MASKING_CONTRACT = FIELD_SELECTION
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"unrelated": ProtectedCategory("context")}
    _tool(settings, lambda *_: ({"email": EMAIL, "name": NAME}, [
        {"label": "Fixed citation", "reference": NAME},
    ]), (FieldSelection("unused"),))
    calls = []

    async def detector(*_args):
        calls.append(True)
        raise AssertionError("detector must not be called")

    monkeypatch.setattr(masking_selected.MaskingDetector, "detect", detector)
    monkeypatch.setattr(disclosure, "_profile", lambda _category: pytest.fail("profile lookup"))

    response = _call(_issued(mcp_setup))

    assert response.json()["result"]["isError"] is False
    assert response.content.find(NAME.encode()) >= 0
    assert response.content.find(EMAIL.encode()) >= 0
    assert calls == []


def test_selected_content_and_citations_are_independent(mcp_setup, settings, monkeypatch):
    settings.DCM_ASSISTANT_MASKING_CONTRACT = FIELD_SELECTION
    profile = MaskingProfile("context", 1, 1, {"email": False, "person_name": True}, True)
    _profiles(monkeypatch, profile)
    _tool(settings, lambda *_: ({
        "contact": EMAIL,
        "rows": [{"note": NAME, "equal_but_unselected": NAME}, {"note": NAME}],
        "unselected": NAME,
    }, [{"label": "Fixed", "reference": f"Citation {NAME}"}]), (
        FieldSelection("people", content={
            ("contact",): "email", ("rows", "*", "note"): "free_text",
        }, sources={("*", "reference"): "free_text"}),
    ))
    calls = _recording_detector(monkeypatch)

    response = _call(_issued(mcp_setup))

    payload = response.json()["result"]
    assert payload["isError"] is False
    result = payload["structuredContent"]["result"]
    assert result["contact"] == "[MASKED]"
    assert result["unselected"] == NAME
    assert result["rows"][0]["equal_but_unselected"] == NAME
    assert all("[NAME_" in row["note"] for row in result["rows"])
    assert "[NAME_" in payload["structuredContent"]["citations"][0]["reference"]
    assert calls == [
        (f"{NAME}\n{NAME}", ["email", "person_name"]),
        (f"Citation {NAME}", ["email", "person_name"]),
    ]
    assert NAME not in payload["structuredContent"]["citations"][0]["reference"]


def test_selected_plain_text_masks_without_name_restoration(mcp_setup, settings, monkeypatch):
    settings.DCM_ASSISTANT_MASKING_CONTRACT = FIELD_SELECTION
    _profiles(monkeypatch, MaskingProfile("context", 1, 1, {"person_name": True}, True))
    _tool(settings, lambda *_: (f"Message from {NAME}", []), (
        FieldSelection("people", content={(): "free_text"}),
    ))
    calls = _recording_detector(monkeypatch)

    response = _call(_issued(mcp_setup))

    result = response.json()["result"]
    assert result["isError"] is False
    assert NAME.encode() not in response.content
    assert b"[NAME_" in response.content
    assert calls == [(f"Message from {NAME}", ["person_name"])]


def test_tool_and_category_selection_do_not_affect_other_tools(mcp_setup, settings, monkeypatch):
    settings.DCM_ASSISTANT_MASKING_CONTRACT = FIELD_SELECTION
    profiles = {
        "people": MaskingProfile("people", 1, 1, {"person_name": True}, True),
        "contacts": MaskingProfile("contacts", 1, 1, {"email": False}, False),
    }
    monkeypatch.setattr(disclosure, "_profile", lambda category: (ProtectedCategory(category), profiles[category]))

    def group_catalogue(chat, user):
        groups = catalogue(chat, user)
        groups[0]["members"][0]["tools"] = ["tool_a", "tool_b"]
        return groups

    settings.DCM_ASSISTANT_GROUP_CATALOGUE = group_catalogue
    settings.DCM_ASSISTANT_MCP_ACTIONS = ["tool_a", "tool_b"]
    settings.DCM_ASSISTANT_TOOL_REGISTRY = [
        ToolSpec("tool_a", "Tool A", "Selected", {"type": "object"},
                 lambda *_: ({"note": NAME, "contact": EMAIL, "other": NAME}, []),
                 masking=(FieldSelection("people", content={("note",): "free_text"}),
                          FieldSelection("contacts", content={("contact",): "email"})),
                 effect="read"),
        ToolSpec("tool_b", "Tool B", "Unselected", {"type": "object"},
                 lambda *_: ({"note": NAME}, []), effect="read"),
    ]
    calls = _recording_detector(monkeypatch)
    issued = _issued(mcp_setup)

    selected = _call(issued, "tool_a")
    unselected = _call(issued, "tool_b")

    result = selected.json()["result"]["structuredContent"]["result"]
    assert "[NAME_" in result["note"]
    assert result["contact"] == "[MASKED]"
    assert result["other"] == NAME
    assert unselected.json()["result"]["isError"] is False
    assert NAME.encode() in unselected.content
    assert calls == [(NAME, ["person_name"])]


@pytest.mark.parametrize("raw", [
    '{"record":{"note":"Synthetic Northstar"}',
    '{"record":{"note":"Synthetic Northstar","note":"second"}}',
])
def test_unreadable_selected_json_fails_closed_without_detector_or_raw_value(
        mcp_setup, settings, monkeypatch, raw):
    settings.DCM_ASSISTANT_MASKING_CONTRACT = FIELD_SELECTION
    _profiles(monkeypatch, MaskingProfile("context", 1, 1, {"person_name": True}, True))
    _tool(settings, lambda *_: (raw, []), (
        FieldSelection("people", content={("record", "note"): "free_text"}),
    ))
    calls = _recording_detector(monkeypatch)

    response = _call(_issued(mcp_setup))

    assert response.json()["result"]["isError"] is True
    assert NAME.encode() not in response.content
    assert calls == []


def test_required_detector_failure_suppresses_selected_value(mcp_setup, settings, monkeypatch, caplog):
    settings.DCM_ASSISTANT_MASKING_CONTRACT = FIELD_SELECTION
    _profiles(monkeypatch, MaskingProfile("context", 1, 1, {"person_name": True}, True))
    _tool(settings, lambda *_: ({"note": NAME}, []), (
        FieldSelection("people", content={("note",): "free_text"}),
    ))

    async def unavailable(*_args):
        raise TimeoutError("synthetic detector failure")

    monkeypatch.setattr(masking_selected.MaskingDetector, "detect", unavailable)
    response = _call(_issued(mcp_setup))

    assert response.json()["result"]["isError"] is True
    assert NAME.encode() not in response.content
    assert "synthetic detector failure" not in caplog.text


def test_selection_preserves_grant_check_and_legacy_missing_profile_refusal(mcp_setup, settings):
    settings.DCM_ASSISTANT_MASKING_CONTRACT = FIELD_SELECTION
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {}
    _tool(settings, lambda *_: ({"note": NAME}, []), (FieldSelection("people"),))
    allowed = _issued(mcp_setup)
    settings.DCM_ASSISTANT_MCP_CLIENTS = {
        **settings.DCM_ASSISTANT_MCP_CLIENTS,
        "second-test-client": {"name": "Second test client", "redirect_uris": [REDIRECT_URI]},
    }
    denied = authorize_and_issue_token(
        mcp_setup["user"], group_ids=[], client_id="second-test-client"
    )[1]
    assert _call(denied).json()["result"]["isError"] is True

    assert _call(allowed).json()["result"]["isError"] is False
    settings.DCM_ASSISTANT_MASKING_CONTRACT = LEGACY
    legacy = _call(allowed)
    assert legacy.json()["result"]["isError"] is True
    assert NAME.encode() not in legacy.content


def _modes(settings, mode):
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_AI_POLICY_APP_ID = "synthetic"
    settings.DCM_AI_POLICY_ENVIRONMENT = "test"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
        1, "synthetic", "test", {"mcp": WorkloadMasking(True, mode, True)})


@pytest.mark.parametrize("mode,expected", [("standard", [NAME]), ("context", [f"{NAME}\n{NAME}"])])
def test_modes_scan_selected_and_additional_text(settings, monkeypatch, mode, expected):
    from django_core_micha.assistant.disclosure import DisclosureSession
    _modes(settings, mode)
    _profiles(monkeypatch, MaskingProfile("context", 1, 1, {"person_name": True}, True))
    calls = _recording_detector(monkeypatch)
    session = DisclosureSession(None, workload="mcp", route="mcp")
    selection = FieldSelection("people", content={("required",): "free_text"},
                               exclude_content=(("excluded",),))
    value = {"required": NAME, "extra": NAME, "excluded": NAME, "number": 7}
    result = async_to_sync(_mask_egress)(value, session, SimpleNamespace(masking=(selection,)))
    assert [call[0] for call in calls] == expected
    assert NAME not in result["required"]
    assert result["excluded"] == NAME
    assert (NAME in result["extra"]) == (mode == "standard")


@pytest.mark.parametrize("selections", [(), (FieldSelection("people"), FieldSelection("people"))])
def test_context_requires_one_selection(settings, selections):
    from django_core_micha.assistant.disclosure import DisclosureSession
    _modes(settings, "context")
    session = DisclosureSession(None, workload="mcp", route="mcp")
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(_mask_egress)({"secret": NAME}, session, SimpleNamespace(masking=selections))


def test_missing_capability_refuses_before_handler(mcp_setup, settings):
    _modes(settings, "context")
    called = []
    _tool(settings, lambda *_: (called.append(True), []), (FieldSelection("people"),))
    issued = _issued(mcp_setup)
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    response = _call(issued)
    assert response.json()["result"]["isError"] is True
    assert called == []
    assert NAME.encode() not in response.content
