"""MCP egress is Standard masking only: the selected fields are masked and nothing else is scanned.

Covered through the real JSON-RPC transport. A workload that declares any other mode (the removed ``context``
mode included) is refused before the tool handler runs.
"""
import json
from types import SimpleNamespace

import pytest
from asgiref.sync import async_to_sync
from rest_framework.test import APIClient

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import disclosure, masking_selected
from django_core_micha.assistant.disclosure import DisclosureSession, FieldSelection, ProtectedCategory, ProtectedPayload
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import ToolSpec, _validate_tool_registry
from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
from django_core_micha.assistant.mcp_service import _mask_egress

from .mcp_test_support import REDIRECT_URI, authorize_and_issue_token, catalogue
from .subscription_support import declare_standard

pytestmark = pytest.mark.django_db(transaction=True)
NAME = "Synthetic Northstar"
EMAIL = "northstar@example.test"
PROFILE = MaskingProfile("context", 1, 1, {"person_name": True}, True)


class _Disclosure:
    active = False

    def mode(self):
        return "standard"

    async def prepare(self, value):
        return value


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


def _result(response):
    return response.json()["result"]["structuredContent"]["result"]


def test_absent_selection_skips_profile(monkeypatch):
    def missing(_):
        raise ValueError("missing profile")
    monkeypatch.setattr(disclosure, "_profile", missing)
    tool = SimpleNamespace(masking=(FieldSelection("missing", content={("note",): "free_text"}),))
    assert async_to_sync(_mask_egress)({"other": NAME}, _Disclosure(), tool) == {"other": NAME}
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(_mask_egress)({"note": NAME}, _Disclosure(), tool)


@pytest.mark.parametrize("surface", ["content", "sources"])
def test_overlapping_selections_refused_by_registry_and_egress(surface):
    selections = (FieldSelection("one", **{surface: {("rows", "*", "note"): "email"}}),
                  FieldSelection("two", **{surface: {("rows", "0"): "free_text"}}))
    tool = ToolSpec("read", "Read", "Read", {"type": "object"}, lambda *_: None, masking=selections, effect="read")
    with pytest.raises(ValueError, match="invalid_tool_registry"):
        _validate_tool_registry([tool])
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(_mask_egress)({"rows": []}, _Disclosure(), tool, surface)


def test_unselected_json_is_byte_identical(mcp_setup, settings):
    raw = '{"note":"Synthetic Northstar","n":1}'
    _tool(settings, lambda *_: (raw, []))
    assert async_to_sync(_mask_egress)(raw, _Disclosure()) == raw
    response = _call(_issued(mcp_setup))
    assert response.json()["result"]["content"][0]["text"] == raw


def test_explicit_empty_selection_uses_no_profile_or_detector(mcp_setup, settings, monkeypatch):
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
    assert NAME.encode() in response.content and EMAIL.encode() in response.content
    assert calls == []


def test_selected_content_and_citations_are_independent(mcp_setup, settings, monkeypatch):
    _profiles(monkeypatch, MaskingProfile("context", 1, 1, {"email": False, "person_name": True}, True))
    _tool(settings, lambda *_: ({
        "contact": EMAIL,
        "rows": [{"note": NAME, "equal_but_unselected": NAME}, {"note": NAME}],
        "unselected": NAME,
    }, [{"label": "Fixed", "reference": f"Citation {NAME}"}]), (
        FieldSelection("people", content={("contact",): "email", ("rows", "*", "note"): "free_text"},
                       sources={("*", "reference"): "free_text"}),
    ))
    calls = _recording_detector(monkeypatch)
    payload = _call(_issued(mcp_setup)).json()["result"]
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


def test_selected_plain_text_masks_without_name_restoration(mcp_setup, settings, monkeypatch):
    _profiles(monkeypatch, MaskingProfile("context", 1, 1, {"person_name": True}, True))
    _tool(settings, lambda *_: (f"Message from {NAME}", []), (FieldSelection("people", content={(): "free_text"}),))
    calls = _recording_detector(monkeypatch)
    response = _call(_issued(mcp_setup))
    assert response.json()["result"]["isError"] is False
    assert NAME.encode() not in response.content and b"[NAME_" in response.content
    assert calls == [(f"Message from {NAME}", ["person_name"])]


def test_tool_and_category_selection_do_not_affect_other_tools(mcp_setup, settings, monkeypatch):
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
    selected, unselected = _call(issued, "tool_a"), _call(issued, "tool_b")
    result = _result(selected)
    assert "[NAME_" in result["note"] and result["contact"] == "[MASKED]" and result["other"] == NAME
    assert unselected.json()["result"]["isError"] is False and NAME.encode() in unselected.content
    assert calls == [(NAME, ["person_name"])]


@pytest.mark.parametrize("raw", [
    '{"record":{"note":"Synthetic Northstar"}',
    '{"record":{"note":"Synthetic Northstar","note":"second"}}',
])
def test_unreadable_selected_json_fails_closed_without_detector_or_raw_value(mcp_setup, settings, monkeypatch, raw):
    _profiles(monkeypatch, MaskingProfile("context", 1, 1, {"person_name": True}, True))
    _tool(settings, lambda *_: (raw, []), (FieldSelection("people", content={("record", "note"): "free_text"}),))
    calls = _recording_detector(monkeypatch)
    response = _call(_issued(mcp_setup))
    assert response.json()["result"]["isError"] is True
    assert NAME.encode() not in response.content and calls == []


def test_required_detector_failure_suppresses_selected_value(mcp_setup, settings, monkeypatch, caplog):
    _profiles(monkeypatch, MaskingProfile("context", 1, 1, {"person_name": True}, True))
    _tool(settings, lambda *_: ({"note": NAME}, []), (FieldSelection("people", content={("note",): "free_text"}),))

    async def unavailable(*_args):
        raise TimeoutError("synthetic detector failure")

    monkeypatch.setattr(masking_selected.MaskingDetector, "detect", unavailable)
    response = _call(_issued(mcp_setup))
    assert response.json()["result"]["isError"] is True
    assert NAME.encode() not in response.content
    assert "synthetic detector failure" not in caplog.text


def test_selection_preserves_the_grant_check(mcp_setup, settings):
    _tool(settings, lambda *_: ({"note": NAME}, []), (FieldSelection("people"),))
    allowed = _issued(mcp_setup)
    settings.DCM_ASSISTANT_MCP_CLIENTS = {
        **settings.DCM_ASSISTANT_MCP_CLIENTS,
        "second-test-client": {"name": "Second test client", "redirect_uris": [REDIRECT_URI]},
    }
    denied = authorize_and_issue_token(mcp_setup["user"], group_ids=[], client_id="second-test-client")[1]
    assert _call(denied).json()["result"]["isError"] is True
    assert _call(allowed).json()["result"]["isError"] is False


def test_standard_scans_only_the_selected_fields(settings, monkeypatch):
    declare_standard(settings)
    _profiles(monkeypatch, PROFILE)
    calls = _recording_detector(monkeypatch)
    session = DisclosureSession(None, workload="mcp", route="mcp")
    selection = FieldSelection("people", content={("required",): "free_text"}, exclude_content=(("excluded",),))
    value = {"required": NAME, "extra": NAME, "excluded": NAME, "number": 7}
    result = async_to_sync(_mask_egress)(value, session, SimpleNamespace(masking=(selection,)))
    assert [call[0] for call in calls] == [NAME]
    assert NAME not in result["required"] and result["extra"] == NAME and result["excluded"] == NAME


@pytest.mark.parametrize("exclusions", [(("",),), (("a", ""),), (("note",), ("note",)), ("note",), (("note",),)])
def test_malformed_or_conflicting_exclusions_are_rejected_by_the_registry(settings, exclusions):
    declare_standard(settings)
    selection = FieldSelection("people", content={("note",): "free_text"}, exclude_content=exclusions)
    tool = ToolSpec("read", "Read", "Read", {"type": "object"}, lambda *_: None, masking=(selection,), effect="read")
    with pytest.raises(ValueError, match="invalid_tool_registry"):
        _validate_tool_registry([tool])


def test_exclusion_conflict_is_also_refused_at_egress(settings, monkeypatch):
    declare_standard(settings)
    _profiles(monkeypatch, PROFILE)
    calls = _recording_detector(monkeypatch)
    session = DisclosureSession(None, workload="mcp", route="mcp")
    selection = FieldSelection("people", content={("note",): "free_text"}, exclude_content=(("note",),))
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(_mask_egress)({"note": NAME}, session, SimpleNamespace(masking=(selection,)))
    assert calls == []


def _payload_tool(settings, monkeypatch, *, release=True, sources=()):
    category = ProtectedCategory("context", {("note",): "free_text"})
    monkeypatch.setattr(disclosure, "_profile", lambda _c: (category, PROFILE))
    disclosure._cache.clear()
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"people": category}
    settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = lambda *_: release
    _tool(settings, lambda *_: ({"shell": NAME, "node": ProtectedPayload("people", "r", "v1", {"note": NAME})},
                                list(sources)), (FieldSelection("people"),))
    return _recording_detector(monkeypatch)


def test_payload_node_is_masked_by_its_category_rules_and_the_rest_is_not_scanned(mcp_setup, settings, monkeypatch):
    calls = _payload_tool(settings, monkeypatch, sources=[{"label": "Fixed", "reference": NAME}])
    response = _call(_issued(mcp_setup))
    body = response.json()["result"]
    assert body["isError"] is False
    result = body["structuredContent"]["result"]
    assert "[NAME_" in result["node"]["note"] and NAME not in json.dumps(result["node"])
    # Standard scans no unselected field: the shell keeps its text. Citations of protected content are dropped.
    assert result["shell"] == NAME and body["structuredContent"]["citations"] == []
    assert [call[0] for call in calls] == [NAME]


def test_denied_release_suppresses_payload(mcp_setup, settings, monkeypatch):
    _payload_tool(settings, monkeypatch, release=False)
    response = _call(_issued(mcp_setup))
    assert response.json()["result"]["isError"] is True
    assert NAME.encode() not in response.content


def test_a_workload_declaring_context_is_refused_before_the_handler_runs(mcp_setup, settings, monkeypatch):
    called = []
    _profiles(monkeypatch, PROFILE)
    _tool(settings, lambda *_: (called.append(True), ({"note": NAME}, []))[1],
          (FieldSelection("people", content={("note",): "free_text"}),))
    _recording_detector(monkeypatch)
    issued = _issued(mcp_setup)
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
        1, "cinevia", "staging", {"mcp": WorkloadMasking(True, "context", True)})
    response = _call(issued)
    assert response.json()["result"]["isError"] is True
    assert called == [] and NAME.encode() not in response.content
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        DisclosureSession(None, workload="mcp", route="mcp").mode()


def test_a_route_mode_pair_naming_context_is_refused(mcp_setup, settings):
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
        1, "cinevia", "staging", {"mcp": WorkloadMasking(True, "standard", True, None, (("mcp", "context"),))})
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        DisclosureSession(None, workload="mcp", route="mcp").mode()


def test_missing_capability_refuses_before_handler(mcp_setup, settings):
    called = []
    _tool(settings, lambda *_: (called.append(True), []), (FieldSelection("people"),))
    issued = _issued(mcp_setup)
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    response = _call(issued)
    assert response.json()["result"]["isError"] is True
    assert called == [] and NAME.encode() not in response.content


def test_revoked_capability_after_token_issue_refuses(mcp_setup, settings, monkeypatch):
    _profiles(monkeypatch, PROFILE)
    called = []
    _tool(settings, lambda *_: (called.append(True), ({"note": NAME}, []))[1],
          (FieldSelection("people", content={("note",): "free_text"}),))
    _recording_detector(monkeypatch)
    issued = _issued(mcp_setup)
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
        1, "cinevia", "staging", {"mcp": WorkloadMasking(False)})
    response = _call(issued)
    assert response.json()["result"]["isError"] is True
    assert called == [] and NAME.encode() not in response.content


def test_capability_revoked_during_the_tool_call_refuses(mcp_setup, settings, monkeypatch):
    _profiles(monkeypatch, PROFILE)

    def handler(*_):
        settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
            1, "cinevia", "staging", {"mcp": WorkloadMasking(False)})
        return {"note": NAME}, []
    _tool(settings, handler, (FieldSelection("people", content={("note",): "free_text"}),))
    calls = _recording_detector(monkeypatch)
    response = _call(_issued(mcp_setup))
    assert response.json()["result"]["isError"] is True
    assert NAME.encode() not in response.content and calls == []


def test_oversized_result_is_bounded(mcp_setup, settings, monkeypatch):
    from django_core_micha.assistant.limits import get_limit
    _profiles(monkeypatch, PROFILE)
    big = "x" * (get_limit("max_prompt_bytes") + 10)
    _tool(settings, lambda *_: ({"note": big}, []), (FieldSelection("people", content={("note",): "free_text"}),))
    _recording_detector(monkeypatch)
    assert _call(_issued(mcp_setup)).json()["result"]["isError"] is True
