import json

import pytest
from asgiref.sync import async_to_sync

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import disclosure, turns
from django_core_micha.assistant.disclosure import ProtectedCategory, ProtectedInputSpec, ProtectedPayload
from django_core_micha.assistant.drivers import openai_api
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import ToolSpec
from django_core_micha.assistant.masking_detector import MaskingDetector
from django_core_micha.assistant.tests.test_protected_input import chat_setup, emit, protected_setup
from django_core_micha.assistant.tests.test_protected_provider_disclosure import CapturingProvider

pytestmark = pytest.mark.django_db
PRIVATE = "Synthetic Alice"


@pytest.fixture
def selected(chat_setup, settings, monkeypatch):
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"
    category = ProtectedCategory("baseline", {("selected",): "free_text", ("date",): "birth_date"})
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": category}
    profile = MaskingProfile("baseline", 5, 1, {"person_name": False, "birth_date": False}, True)
    monkeypatch.setattr(disclosure, "_profile", lambda _: (settings.DCM_ASSISTANT_PROTECTED_CATEGORIES["test-source"], profile))
    disclosure._cache.clear()
    calls = []

    async def detect(_, text, types):
        calls.append((text, types))
        spans = []
        start = text.find(PRIVATE)
        while start >= 0:
            spans.append({"start": start, "end": start + len(PRIVATE), "type": "person_name"})
            start = text.find(PRIVATE, start + len(PRIVATE))
        return {"schema": 1, "spans": spans}

    monkeypatch.setattr(MaskingDetector, "detect", detect)
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    return chat_setup, client, calls


@pytest.mark.parametrize("kind", [None, "birth_date", "free_text"])
def test_message_context_and_replay(selected, settings, monkeypatch, kind):
    (user, chat), client, calls = selected
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1", kind)
    monkeypatch.setattr(turns, "build_turn_context", lambda *_, **__: {
        "raw": "Unrelated context", "protected": ProtectedPayload("test-source", "context", "v1",
            {"selected": PRIVATE, "date": "synthetic date", "other": "Unrelated context"})})
    row = async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    assert row.protected_input["selection"]
    expected = PRIVATE if kind is None else "[MASKED]"
    assert row.protected_input["text"] == expected
    body = json.dumps(client.requests)
    assert '"selected": "[MASKED]"' in body.replace('\\', '')
    assert "synthetic date" not in body and body.count(PRIVATE) == (1 if kind is None else 0)
    assert [text for text, _ in calls] == ([PRIVATE, PRIVATE] if kind == "free_text" else [PRIVATE])
    async_to_sync(turns.run_turn)(chat, user, "second", emit)
    history = [item for item in client.requests[-1]["input"] if item.get("role") == "user"]
    assert history[0]["content"] == expected
    if kind is not None:
        assert PRIVATE not in json.dumps(client.requests[-1])


@pytest.mark.parametrize("change", ["rules", "mode", "contract", "tamper", "revoked"])
def test_changed_or_unverified_history_refuses(selected, settings, monkeypatch, protected_setup, change):
    (user, chat), client, _ = selected
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1", "birth_date")
    row = async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    if change == "rules":
        settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": ProtectedCategory("baseline", {})}
    elif change == "mode":
        settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1", None)
    elif change == "contract":
        settings.DCM_ASSISTANT_MASKING_CONTRACT = "legacy"
        settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1")
    elif change == "tamper":
        row.protected_input["selection"] = "0" * 64
        row.save(update_fields=["protected_input"])
    else:
        protected_setup["release_allowed"] = False
    frames = []
    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "follow-up", collect)
    assert len(client.requests) == 1
    assert {"type": "notice", "code": "protected_history_unverified"} in frames


@pytest.mark.parametrize("kind", ["ordinary", None, "birth_date", "free_text", "invalid_profile"])
def test_detector_outage_and_profile_fail_closed(selected, settings, monkeypatch, kind):
    (user, chat), client, _ = selected
    async def fail(*_):
        raise TimeoutError(PRIVATE)
    monkeypatch.setattr(MaskingDetector, "detect", fail)
    settings.DCM_ASSISTANT_PROTECTED_INPUT = (lambda *_: None) if kind == "ordinary" else (
        lambda *_: ProtectedInputSpec("test-source", "release", "v1", None if kind == "invalid_profile" else kind))
    if kind == "invalid_profile":
        monkeypatch.setattr(disclosure, "_profile", lambda *_: (_ for _ in ()).throw(ValueError()))
    if kind in ("free_text", "invalid_profile"):
        with pytest.raises(DriverError, match="protected_content_unavailable"):
            async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
        assert client.requests == []
    else:
        async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
        assert len(client.requests) == 1


def test_tool_continuation_and_cache_isolation(selected, settings, monkeypatch):
    (user, chat), _, calls = selected
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1", "birth_date")
    client = CapturingProvider(use_tool=True)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec("lookup", "Lookup", "Lookup", {},
        lambda *_: (ProtectedPayload("test-source", "tool", "v1", {"selected": PRIVATE, "other": PRIVATE}),
                   [{"label": "suppressed"}]))])
    async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    assert len(client.requests) == 2
    assert PRIVATE not in json.dumps(client.requests[0])
    assert PRIVATE in json.dumps(client.requests[1])
    tool_text = next(row["output"] for row in client.requests[1]["input"]
                     if row.get("type") == "function_call_output")
    assert json.loads(tool_text) == {"selected": "[MASKED]", "other": PRIVATE}
    assert "suppressed" not in json.dumps(client.requests)
    assert [text for text, _ in calls] == [PRIVATE]
    session = disclosure.DisclosureSession(user, chat)
    payload = {"selected": PRIVATE}
    first = async_to_sync(session.prepare)(ProtectedPayload("test-source", "cache", "v1", payload, {}))
    second = async_to_sync(session.prepare)(ProtectedPayload("test-source", "cache", "v1", payload, {("selected",): "birth_date"}))
    assert first == payload and second == {"selected": "[MASKED]"}
