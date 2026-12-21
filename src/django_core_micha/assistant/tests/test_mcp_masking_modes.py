"""T3: MCP egress under the modes contract through the real JSON-RPC transport."""
import json

import pytest

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant.disclosure import FieldSelection, ProtectedPayload
from django_core_micha.assistant.tests.test_mcp_field_selection import (
    NAME, _call, _issued, _modes, _profiles, _recording_detector, _tool,
)

pytestmark = pytest.mark.django_db(transaction=True)
PROFILE = MaskingProfile("context", 1, 1, {"person_name": True}, True)


def _run(mcp_setup, settings, monkeypatch, handler, selections, mode="context"):
    _modes(settings, mode)
    _profiles(monkeypatch, PROFILE)
    _tool(settings, handler, selections)
    calls = _recording_detector(monkeypatch)
    return _call(_issued(mcp_setup)), calls


def test_context_response_bytes_and_one_batched_detector_call(mcp_setup, settings, monkeypatch):
    response, calls = _run(mcp_setup, settings, monkeypatch, lambda *_: (
        {"note": NAME, "rows": [{"text": NAME}], "id": "6f1c0a52-1d2e-4a3b-9c4d-5e6f7a8b9c0d", "n": 3},
        [{"label": "Source", "reference": NAME}]),
        (FieldSelection("people", content={("note",): "free_text"}),))
    payload = response.json()["result"]
    assert payload["isError"] is False
    assert NAME.encode() not in response.content
    result = payload["structuredContent"]["result"]
    assert result["n"] == 3 and result["id"] == "6f1c0a52-1d2e-4a3b-9c4d-5e6f7a8b9c0d"
    # One batched call for the content, one for the citations; keys, UUIDs and numbers never reach the detector.
    assert [call[0] for call in calls] == [f"{NAME}\n{NAME}", f"Source\n{NAME}"]
    assert all("note" not in call[0] and "6f1c0a52" not in call[0] for call in calls)


def test_standard_scans_only_selected_fields_under_modes(mcp_setup, settings, monkeypatch):
    response, calls = _run(mcp_setup, settings, monkeypatch, lambda *_: (
        {"note": NAME, "other": NAME}, []),
        (FieldSelection("people", content={("note",): "free_text"}),), mode="standard")
    result = response.json()["result"]["structuredContent"]["result"]
    assert result["other"] == NAME and NAME not in result["note"]
    assert calls == [(NAME, ["person_name"])]


def test_context_scans_citations_independently_and_excludes_by_path(mcp_setup, settings, monkeypatch):
    response, calls = _run(mcp_setup, settings, monkeypatch, lambda *_: (
        {"note": NAME, "kept": NAME}, [{"label": f"Label {NAME}", "reference": f"Citation {NAME}"}]),
        (FieldSelection("people", content={("note",): "free_text"}, sources={("*", "reference"): "free_text"},
                        exclude_content=(("kept",),), exclude_sources=(("*", "label"),)),))
    payload = response.json()["result"]["structuredContent"]
    assert payload["result"]["kept"] == NAME
    assert NAME not in payload["citations"][0]["reference"]
    assert payload["citations"][0]["label"] == f"Label {NAME}"
    assert [call[0] for call in calls] == [NAME, f"Citation {NAME}"]


@pytest.mark.parametrize("selections", [(), (FieldSelection("a"), FieldSelection("b"))])
def test_context_tool_with_zero_or_two_selections_is_refused(mcp_setup, settings, monkeypatch, selections):
    response, calls = _run(mcp_setup, settings, monkeypatch, lambda *_: ({"note": NAME}, []), selections)
    assert response.json()["result"]["isError"] is True
    assert NAME.encode() not in response.content and calls == []


@pytest.mark.parametrize("raw", ['{"note":"Synthetic Northstar"', '{"note":"a","note":"b"}', "[1,"])
def test_context_unreadable_json_fails_closed(mcp_setup, settings, monkeypatch, raw):
    response, calls = _run(mcp_setup, settings, monkeypatch, lambda *_: (raw, []),
                           (FieldSelection("people", content={("note",): "free_text"}),))
    assert response.json()["result"]["isError"] is True
    assert NAME.encode() not in response.content and calls == []


@pytest.mark.parametrize("exclusions", [(("",),), (("a", ""),), (("note",), ("note",)), ("note",), (("note",),)])
def test_malformed_or_conflicting_exclusions_are_rejected_by_the_registry(settings, exclusions):
    from django_core_micha.assistant.hooks import ToolSpec, _validate_tool_registry
    _modes(settings, "context")
    selection = FieldSelection("people", content={("note",): "free_text"}, exclude_content=exclusions)
    tool = ToolSpec("read", "Read", "Read", {"type": "object"}, lambda *_: None, masking=(selection,), effect="read")
    with pytest.raises(ValueError, match="invalid_tool_registry"):
        _validate_tool_registry([tool])


def test_exclusion_conflict_is_also_refused_at_egress(settings, monkeypatch):
    from types import SimpleNamespace
    from asgiref.sync import async_to_sync
    from django_core_micha.assistant.disclosure import DisclosureSession
    from django_core_micha.assistant.drivers.base import DriverError
    from django_core_micha.assistant.mcp_service import _mask_egress
    _modes(settings, "context")
    _profiles(monkeypatch, PROFILE)
    calls = _recording_detector(monkeypatch)
    session = DisclosureSession(None, workload="mcp", route="mcp")
    selection = FieldSelection("people", content={("note",): "free_text"}, exclude_content=(("note",),))
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(_mask_egress)({"note": NAME}, session, SimpleNamespace(masking=(selection,)))
    assert calls == []


def test_payload_node_is_prepared_once_and_not_rescanned(mcp_setup, settings, monkeypatch):
    from django_core_micha.assistant.disclosure import ProtectedCategory
    from django_core_micha.assistant import disclosure
    category = ProtectedCategory("context", {("note",): "free_text"})
    monkeypatch.setattr(disclosure, "_profile", lambda _c: (category, PROFILE))
    _modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"people": category}
    settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = lambda *_: True
    _tool(settings, lambda *_: ({"shell": NAME, "node": ProtectedPayload("people", "r", "v1", {"note": NAME})}, []),
          (FieldSelection("people"),))
    calls = _recording_detector(monkeypatch)
    response = _call(_issued(mcp_setup))
    body = response.json()["result"]
    assert body["isError"] is False
    assert NAME.encode() not in response.content
    texts = [call[0] for call in calls]
    assert texts.count(NAME) == 2 and all(NAME in text for text in texts)


def test_denied_release_suppresses_payload(mcp_setup, settings, monkeypatch):
    from django_core_micha.assistant.disclosure import ProtectedCategory
    from django_core_micha.assistant import disclosure
    category = ProtectedCategory("context", {("note",): "free_text"})
    monkeypatch.setattr(disclosure, "_profile", lambda _c: (category, PROFILE))
    _modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"people": category}
    settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = lambda *_: False
    _tool(settings, lambda *_: ({"node": ProtectedPayload("people", "r", "v1", {"note": NAME})}, []),
          (FieldSelection("people"),))
    _recording_detector(monkeypatch)
    response = _call(_issued(mcp_setup))
    assert response.json()["result"]["isError"] is True
    assert NAME.encode() not in response.content


def test_revoked_capability_after_token_issue_refuses(mcp_setup, settings, monkeypatch):
    _modes(settings, "context")
    _profiles(monkeypatch, PROFILE)
    called = []
    _tool(settings, lambda *_: (called.append(True), ({"note": NAME}, []))[1],
          (FieldSelection("people", content={("note",): "free_text"}),))
    _recording_detector(monkeypatch)
    issued = _issued(mcp_setup)
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
        1, "synthetic", "test", {"mcp": WorkloadMasking(False, "context", True)})
    response = _call(issued)
    assert response.json()["result"]["isError"] is True
    assert called == [] and NAME.encode() not in response.content


def test_oversized_context_result_is_bounded(mcp_setup, settings, monkeypatch):
    from django_core_micha.assistant.limits import get_limit
    big = "x" * (get_limit("max_prompt_bytes") + 10)
    response, _ = _run(mcp_setup, settings, monkeypatch, lambda *_: ({"note": big}, []),
                       (FieldSelection("people", content={("note",): "free_text"}),))
    assert response.json()["result"]["isError"] is True


def test_payload_in_content_keeps_independently_masked_sources(mcp_setup, settings, monkeypatch):
    from django_core_micha.assistant import disclosure
    from django_core_micha.assistant.disclosure import ProtectedCategory
    category = ProtectedCategory("context", {("note",): "free_text"})
    monkeypatch.setattr(disclosure, "_profile", lambda _c: (category, PROFILE))
    _modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"people": category}
    settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = lambda *_: True
    _tool(settings, lambda *_: ({"node": ProtectedPayload("people", "r", "v1", {"note": NAME})},
                                [{"label": "Fixed", "reference": f"Citation {NAME}"}]),
          (FieldSelection("people"),))
    _recording_detector(monkeypatch)
    response = _call(_issued(mcp_setup))
    payload = response.json()["result"]["structuredContent"]
    assert response.json()["result"]["isError"] is False
    assert NAME.encode() not in response.content
    assert payload["citations"][0]["label"] == "Fixed" and "Citation" in payload["citations"][0]["reference"]


def test_capability_revoked_during_the_tool_call_refuses(mcp_setup, settings, monkeypatch):
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking

    def handler(*_):
        settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
            1, "synthetic", "test", {"mcp": WorkloadMasking(False, "context", True)})
        return {"note": NAME}, []
    response, calls = _run(mcp_setup, settings, monkeypatch, handler,
                           (FieldSelection("people", content={("note",): "free_text"}),))
    assert response.json()["result"]["isError"] is True
    assert NAME.encode() not in response.content and calls == []


@pytest.mark.parametrize("path", [("node",), ("node", "note")])
def test_outer_rule_reaching_a_nested_payload_refuses(mcp_setup, settings, monkeypatch, path):
    from django_core_micha.assistant import disclosure
    from django_core_micha.assistant.disclosure import ProtectedCategory
    category = ProtectedCategory("context", {("note",): "free_text"})
    monkeypatch.setattr(disclosure, "_profile", lambda _c: (category, PROFILE))
    _modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"people": category}
    settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = lambda *_: True
    _tool(settings, lambda *_: ({"node": ProtectedPayload("people", "r", "v1", {"note": NAME})}, []),
          (FieldSelection("people", content={path: "free_text"}),))
    _recording_detector(monkeypatch)
    response = _call(_issued(mcp_setup))
    assert response.json()["result"]["isError"] is True
    assert NAME.encode() not in response.content
