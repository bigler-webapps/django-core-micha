import asyncio
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

from django_core_micha.assistant import turns
from django_core_micha.assistant.drivers import anthropic_api, openai_api
from django_core_micha.assistant.drivers.claude_cli import ClaudeCliDriver
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import ProtectedToolPolicy, ProtectedToolResult, ToolSpec
from django_core_micha.assistant.models import AssistantChat, AssistantTurn
from django_core_micha.assistant.tests.test_cli_pre_init import _cli_proc
from django_core_micha.assistant.tests.test_protected_tool_results import FakeProvider, accounting


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["anthropic", "openai"])
@pytest.mark.parametrize("deny_at", [1, 2])
def test_revoked_result_cancels_turn_before_disclosure(monkeypatch, kind, deny_at, caplog):
    driver_name = f"{kind}_api"
    user = get_user_model().objects.create_user(username="protected-turn")
    chat = AssistantChat.objects.create(owner=user, selected_driver=driver_name, selected_model="test")
    client = FakeProvider(kind)
    driver = anthropic_api.AnthropicDriver(client) if kind == "anthropic" else openai_api.OpenAIDriver(client)
    events = []

    def lookup(user, chat, arguments, trust):
        events.append("lookup")
        return ProtectedToolResult("synthetic protected content", [], (len(events),))

    def authorize(user, chat, results):
        events.append("check")
        return len(results) < deny_at

    tool = ToolSpec("lookup", "Lookup", "Lookup", {}, lookup)
    policy = ProtectedToolPolicy(frozenset({"lookup"}), authorize)
    monkeypatch.setattr(turns, "resolve_credential", lambda *_: ("key", "deployment"))
    monkeypatch.setattr(turns, "tools_for_chat", lambda _: [tool])
    monkeypatch.setattr(turns, "_make_driver", lambda *_: driver)
    catalogue = [{"driver": driver_name, "model": "test", "name": "test", "efforts": ["medium"],
                  "billing": "pay_per_use", "default": True}]

    async def execute():
        with pytest.raises(turns.AccessLost):
            await turns.run_turn(chat, user, "hello", AsyncMock())

    with override_settings(DCM_ASSISTANT_CATALOGUE=catalogue,
                           DCM_ASSISTANT_PROTECTED_TOOL_POLICY=lambda _: policy):
        async_to_sync(execute)()
    row = AssistantTurn.objects.get(chat=chat)
    assert (row.state, row.error_code, row.assistant_text, row.tool_trace) == ("cancelled", "access_lost", "", [])
    assert events == ["lookup", "check"] * deny_at
    assert len(client.requests) == deny_at
    assert "synthetic protected content" not in str(client.requests[0])
    if deny_at == 2:
        assert "synthetic protected content" in str(client.requests[1])
    assert "synthetic protected content" not in caplog.text


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["anthropic", "openai"])
def test_user_stop_after_protected_lookup_cancels_continuation(monkeypatch, kind):
    driver_name = f"{kind}_api"
    user = get_user_model().objects.create_user(username="stopped-turn")
    chat = AssistantChat.objects.create(owner=user, selected_driver=driver_name, selected_model="test")
    client = FakeProvider(kind)
    driver = anthropic_api.AnthropicDriver(client) if kind == "anthropic" else openai_api.OpenAIDriver(client)
    tool = ToolSpec("lookup", "Lookup", "Lookup", {},
                    lambda *_: ProtectedToolResult("synthetic protected content", [], (1,)))
    policy = ProtectedToolPolicy(frozenset({"lookup"}), lambda *_: True)
    monkeypatch.setattr(turns, "resolve_credential", lambda *_: ("key", "deployment"))
    monkeypatch.setattr(turns, "tools_for_chat", lambda _: [tool])
    monkeypatch.setattr(turns, "_make_driver", lambda *_: driver)
    catalogue = [{"driver": driver_name, "model": "test", "name": "test", "efforts": ["medium"],
                  "billing": "pay_per_use", "default": True}]

    async def execute():
        stop = asyncio.Event()

        async def emit(event):
            if event.get("type") == "tool" and event.get("phase") == "end":
                stop.set()

        with pytest.raises(asyncio.CancelledError):
            await turns.run_turn(chat, user, "hello", emit, cancel_event=stop)

    with override_settings(DCM_ASSISTANT_CATALOGUE=catalogue,
                           DCM_ASSISTANT_PROTECTED_TOOL_POLICY=lambda _: policy):
        async_to_sync(execute)()
    row = AssistantTurn.objects.get(chat=chat)
    assert (row.state, row.error_code) == ("cancelled", "cancelled")
    assert len(client.requests) == 1
    assert "synthetic protected content" not in str(client.requests)


@pytest.mark.parametrize("resume", [False, True])
def test_non_opted_in_cli_starts_and_preserves_session(monkeypatch, tmp_path, resume):
    import django_core_micha.assistant.drivers.claude_cli as cli

    monkeypatch.setattr(cli.shutil, "which", lambda _: "claude")
    session = "existing-session"
    if resume:
        project = tmp_path / "chat" / "config" / "projects" / "project"
        project.mkdir(parents=True)
        (project / f"{session}.jsonl").write_text("", encoding="utf-8")
    rows = [
        {"type": "system", "subtype": "init", "tools": ["mcp__dcm_tools__lookup"],
         "mcp_servers": [{"name": "dcm_tools", "status": "connected"}]},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "hello"}]}},
        {"type": "result", "usage": {"input_tokens": 1, "output_tokens": 1}},
    ]
    proc = _cli_proc([(json.dumps(row) + "\n").encode() for row in rows])
    calls = []

    async def factory(*args, **kwargs):
        calls.append(args)
        return proc

    tool = ToolSpec("lookup", "Lookup", "Lookup", {}, lambda *_: ("ordinary", []))
    driver = ClaudeCliDriver(process_factory=factory, kill_tree=lambda _: None)

    async def execute():
        return [event async for event in driver.stream(prompt="hello", model="test", credential="key",
                chat=NS(pk="chat"), tools=[tool], session_id=session if resume else None)]

    with override_settings(DCM_ASSISTANT_CLI_ROOT=tmp_path):
        events = async_to_sync(execute)()
    assert len(calls) == 1
    assert ("--resume" in calls[0]) is resume
    if resume:
        assert calls[0][calls[0].index("--resume") + 1] == session
    assert [event["text"] for event in events if event["type"] == "delta"] == ["hello"]
    assert any(event["type"] == "session" for event in events)


@pytest.mark.django_db
def test_non_opted_in_driver_cancelled_error_keeps_failed_outcome(monkeypatch):
    user = get_user_model().objects.create_user(username="ordinary-stop")
    chat = AssistantChat.objects.create(owner=user, selected_driver="openai_api", selected_model="test")

    class Driver:
        async def stream(self, **kwargs):
            raise DriverError("cancelled")
            yield

    monkeypatch.setattr(turns, "resolve_credential", lambda *_: ("key", "deployment"))
    monkeypatch.setattr(turns, "_make_driver", lambda *_: Driver())
    catalogue = [{"driver": "openai_api", "model": "test", "name": "test", "efforts": ["medium"],
                  "billing": "pay_per_use", "default": True}]

    async def execute():
        stop = asyncio.Event()
        stop.set()
        with pytest.raises(DriverError, match="cancelled"):
            await turns.run_turn(chat, user, "hello", AsyncMock(), cancel_event=stop)

    with override_settings(DCM_ASSISTANT_CATALOGUE=catalogue):
        async_to_sync(execute)()
    row = AssistantTurn.objects.get(chat=chat)
    assert (row.state, row.error_code) == ("failed", "cancelled")


@pytest.mark.django_db
def test_opted_in_cli_rebuilds_each_turn_without_resuming_old_session(monkeypatch, tmp_path):
    import django_core_micha.assistant.drivers.claude_cli as cli

    user = get_user_model().objects.create_user(username="ordinary-cli-policy")
    chat = AssistantChat.objects.create(owner=user, selected_driver="claude_cli", selected_model="test",
                                        session_driver="claude_cli", session_reference="old-session")
    project = tmp_path / "projects" / "project"
    project.mkdir(parents=True)
    (project / "old-session.jsonl").write_text("", encoding="utf-8")
    monkeypatch.setattr(cli, "_session_dirs", lambda *_: (tmp_path, tmp_path, tmp_path))
    monkeypatch.setattr(turns, "resolve_credential", lambda *_: ("key", "deployment"))
    monkeypatch.setattr(turns, "tools_for_chat", lambda _: [])
    calls = []

    class Driver:
        async def stream(self, **kwargs):
            calls.append(kwargs)
            yield {"type": "session", "session_id": "new-session"}

    monkeypatch.setattr(turns, "_make_driver", lambda *_: Driver())
    policy = ProtectedToolPolicy(frozenset({"lookup"}), lambda *_: True)
    catalogue = [{"driver": "claude_cli", "model": "test", "name": "test", "efforts": ["medium"],
                  "billing": "pay_per_use", "default": True}]

    async def execute():
        await turns.run_turn(chat, user, "first", AsyncMock())
        await turns.run_turn(chat, user, "second", AsyncMock())

    with override_settings(DCM_ASSISTANT_CATALOGUE=catalogue,
                           DCM_ASSISTANT_PROTECTED_TOOL_POLICY=lambda _: policy):
        async_to_sync(execute)()
    assert [call["session_id"] for call in calls] == [None, None]
    assert "first" in calls[1]["prompt"]
