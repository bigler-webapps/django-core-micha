import pytest
from asgiref.sync import async_to_sync

from django_core_micha.assistant import turns
from django_core_micha.assistant.disclosure import ProtectedCategory, ProtectedInputSpec
from django_core_micha.assistant.drivers import openai_api
from django_core_micha.assistant.drivers.base import DriverError, invoke_tool
from django_core_micha.assistant.hooks import ToolSpec
from django_core_micha.assistant.tests.test_chat_field_selection import selected
from django_core_micha.assistant.tests.test_protected_input import chat_setup, emit, protected_setup

pytestmark = pytest.mark.django_db


def test_invalid_contract_refuses_ordinary_chat(selected, settings):
    (user, chat), client, _ = selected
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "invalid"
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ordinary", emit)
    assert client.requests == []


def test_legacy_record_cannot_replay_under_selection(selected, settings):
    (user, chat), client, _ = selected
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "legacy"
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": ProtectedCategory("baseline", {})}
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1")
    # Legacy's detector is enabled by the shared synthetic profile.
    async_to_sync(turns.run_turn)(chat, user, "ordinary", emit)
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"
    frames = []
    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "follow-up", collect)
    assert len(client.requests) == 1
    assert {"type": "notice", "code": "protected_history_unverified"} in frames


def test_unprotected_tool_sources_remain_available(selected):
    (user, chat), _, calls = selected
    source = {"label": "Synthetic Alice", "reference": "example"}
    tool = ToolSpec("lookup", "Lookup", "Lookup", {}, lambda *_: ("ordinary", [source]))
    content, sources = async_to_sync(invoke_tool)(tool, user, chat, {}, "cloud")
    assert content == "ordinary" and sources == [source]
    assert calls == []


def test_modes_missing_capability_refuses_ordinary_chat(selected, settings):
    (user, chat), client, calls = selected
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ordinary", emit)
    assert client.requests == []
    assert calls == []


def test_context_requires_input_spec(selected, settings):
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
    (user, chat), client, calls = selected
    settings.DCM_AI_POLICY_APP_ID = "synthetic"
    settings.DCM_AI_POLICY_ENVIRONMENT = "test"
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
        1, "synthetic", "test", {"chat": WorkloadMasking(True, "context", True)})
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ordinary", emit)
    assert client.requests == []
    assert calls == []
