import json

import pytest
from asgiref.sync import async_to_sync

from django_core_micha.assistant import hooks, turns
from django_core_micha.assistant.disclosure import DisclosureSession, ProtectedPayload
from django_core_micha.assistant.drivers import anthropic_api, openai_api
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.protected_input import verified_input
from django_core_micha.assistant.tests.test_protected_input import (
    PRIVATE, assert_no_usage, chat_setup, emit, protected_setup, use_route,
)
from django_core_micha.assistant.tests.test_protected_provider_disclosure import CapturingProvider

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("driver_type", [openai_api.OpenAIDriver, anthropic_api.AnthropicDriver])
def test_context_hook_including_raw_input_is_masked(chat_setup, settings, monkeypatch, driver_type):
    user, chat = chat_setup
    use_route(chat, driver_type)
    received = []

    def context_hook(chat, user, message, turn):
        received.append(message)
        # Standard masking: the raw input echoed by the hook is protected only because its field is selected.
        return ProtectedPayload("test-source", "context", "v1", {"date": "synthetic context", "message": message},
                                {("date",): "birth_date", ("message",): "birth_date"})

    settings.DCM_ASSISTANT_TURN_CONTEXT = context_hook
    monkeypatch.setattr(turns, "build_turn_context", hooks.build_turn_context)
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: driver_type(client))
    message = PRIVATE + " synthetic-context-marker"
    async_to_sync(turns.run_turn)(chat, user, message, emit)
    assert received == [message]
    assert len(client.requests) == 1
    payload = json.dumps(client.requests)
    assert PRIVATE not in payload
    assert "synthetic-context-marker" not in payload and "synthetic context" not in payload


def assert_followup_refused(chat, user, client):
    before = len(client.requests)
    frames = []

    async def collect(frame):
        frames.append(frame)

    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "follow-up", collect)
    assert len(client.requests) == before
    assert {"type": "notice", "code": "protected_history_unverified"} in frames
    assert_no_usage(chat)


def test_history_without_input_release_is_refused(chat_setup, monkeypatch):
    user, chat = chat_setup
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    row = async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    _, release = verified_input(row)
    session = DisclosureSession(user, chat, workload="chat", route="openai_api")
    session.add_replay([release])
    async_to_sync(session.recheck)()
    row.protected_replay = [item for item in row.protected_replay if item != row.protected_input["release"]]
    row.save(update_fields=["protected_replay"])
    assert_followup_refused(chat, user, client)


def test_input_provenance_is_bound_to_turn_sequence(chat_setup, monkeypatch):
    user, chat = chat_setup
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    row = async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    verified_input(row)
    row.sequence += 1
    row.save(update_fields=["sequence"])
    with pytest.raises(ValueError):
        verified_input(row)
    assert_followup_refused(chat, user, client)
