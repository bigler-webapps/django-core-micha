import copy
import json
from types import SimpleNamespace as NS

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant.drivers import anthropic_api, openai_api, claude_cli
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import ToolSpec
from django_core_micha.assistant.tests.test_cli_pre_init import _cli_proc

from .release_support import release  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _release(release):
    release(models=["test", "selected-model"])


@pytest.fixture
def user():
    return get_user_model().objects.create_user(username="lookup-user", password="secret")


class AnthropicStream:
    def __init__(self, number): self.number = number
    async def __aenter__(self): return self
    async def __aexit__(self, *_): pass
    def __aiter__(self):
        async def events():
            if False: yield None
        return events()
    @property
    def text_stream(self): return self.__aiter__()
    async def get_final_message(self):
        return NS(content=[{"type": "tool_use", "id": str(self.number), "name": "lookup", "input": {}}],
                  usage=NS(input_tokens=1, output_tokens=1))


class Provider:
    def __init__(self):
        self.requests = []
        self.messages = NS(stream=self.anthropic)
        self.responses = NS(create=self.openai)
    def anthropic(self, **request):
        self.requests.append(copy.deepcopy(request))
        return AnthropicStream(len(self.requests))
    async def openai(self, **request):
        self.requests.append(copy.deepcopy(request))
        number = len(self.requests)
        async def events():
            yield NS(type="response.output_item.added", item=NS(type="function_call", id=str(number),
                call_id=str(number), name="lookup", arguments="{}"))
            yield NS(type="response.completed", response=NS(usage=NS(input_tokens=1, output_tokens=1), output=[]))
        return events()


def _guard_rows():
    return list(AIGuardReservation.objects.order_by("reference").values_list("status", flat=True))


@pytest.mark.parametrize("kind", ["anthropic", "openai"])
def test_lookup_rechecks_access_but_continuation_can_use_prior_result(user, kind):
    client = Provider()
    driver = anthropic_api.AnthropicDriver(client) if kind == "anthropic" else openai_api.OpenAIDriver(client)
    checks = []
    def lookup(*_):
        checks.append(True)
        if len(checks) > 2: raise DriverError("access_lost")
        return f"previously authorized text {len(checks)}", []
    tool = ToolSpec("lookup", "Lookup", "Lookup", {}, lookup)
    async def collect():
        return [event async for event in driver.stream(model="test", messages=[], tools=[tool],
                                                       user=user, chat=NS(pk=2))]
    with pytest.raises(DriverError, match="access_lost"):
        async_to_sync(collect)()
    assert len(checks) == 3 and len(client.requests) == 3
    assert _guard_rows() == ["settled", "settled", "settled"]  # every provider request was reserved and charged
    assert "previously authorized text 1" in str(client.requests[1])
    assert "previously authorized text 1" in str(client.requests[2])
    assert "previously authorized text 2" in str(client.requests[2])
    assert "previously authorized text" not in str(client.requests[0])


def test_cli_offers_tool_and_resumes_session(monkeypatch, tmp_path, user):
    monkeypatch.setattr(claude_cli.shutil, "which", lambda _: "claude")
    project = tmp_path / "chat" / "config" / "projects" / "project"
    project.mkdir(parents=True)
    (project / "session.jsonl").write_text("", encoding="utf-8")
    calls, argv_seen = [], []
    tool = ToolSpec("lookup", "Lookup", "Lookup", {}, lambda *_: (calls.append(True) or "allowed", []))
    async def factory(*argv, **kwargs):
        argv_seen.extend(argv)
        config = json.loads((tmp_path / "chat" / "bridge.json").read_text(encoding="utf-8"))
        import asyncio
        host, port = config["endpoint"].removeprefix("tcp:").rsplit(":", 1)
        reader, writer = await asyncio.open_connection(host, int(port))
        writer.write((json.dumps({"nonce": config["nonce"], "name": "lookup", "arguments": {}}) + "\n").encode())
        await writer.drain()
        response = json.loads(await reader.readline())
        writer.close()
        await writer.wait_closed()
        assert response == {"status": "ok", "content": "allowed"}
        rows = [
            {"type": "system", "subtype": "init", "tools": ["mcp__dcm_tools__lookup"],
             "mcp_servers": [{"name": "dcm_tools", "status": "connected"}]},
            {"type": "result", "usage": {"input_tokens": 1, "output_tokens": 1}},
        ]
        return _cli_proc([(json.dumps(row) + "\n").encode() for row in rows])
    driver = claude_cli.ClaudeCliDriver(process_factory=factory, kill_tree=lambda _: None)
    async def collect():
        return [event async for event in driver.stream(prompt="p", model="selected-model", tools=[tool],
            credential="token", chat=NS(pk="chat"), session_id="session", user=user)]
    with override_settings(DCM_ASSISTANT_CLI_ROOT=tmp_path):
        async_to_sync(collect)()
    assert calls == [True]
    assert argv_seen[argv_seen.index("--resume") + 1] == "session"
    assert argv_seen[argv_seen.index("--model") + 1] == "selected-model"
    assert argv_seen[argv_seen.index("--allowedTools") + 1] == "mcp__dcm_tools__lookup"


@pytest.mark.parametrize("kind", ["anthropic", "openai"])
def test_hosted_continuation_rechecks_access_before_provider_request(monkeypatch, user, kind):
    from django_core_micha.assistant.execution import ExecutionSession
    client = Provider()
    driver = anthropic_api.AnthropicDriver(client) if kind == "anthropic" else openai_api.OpenAIDriver(client)
    session = ExecutionSession()
    session.reservation_attempted = True
    session.container_id = "existing"
    execution = NS(session=session, reserved_usd_micros=0, tool_version="code_execution", max_continuations=5)
    checks = []
    async def authorize():
        checks.append(True)
        return len(checks) == 1
    # The initial dataset refresh is distinct from the final request-boundary check.
    module = anthropic_api if kind == "anthropic" else openai_api
    async def uploaded(*args): return ([], execution)
    async def refreshed(*args): pass
    monkeypatch.setattr(module, "_upload_execution_inputs", uploaded)
    if kind == "openai": monkeypatch.setattr(module, "_upload_refreshed_execution_inputs", refreshed)
    calls = []
    tool = ToolSpec("lookup", "Lookup", "Lookup", {}, lambda *_: (calls.append(True) or "allowed", []))
    async def collect():
        return [event async for event in driver.stream(model="test", messages=[], tools=[tool], user=user,
            chat=NS(pk=2), execution=execution, authorize=authorize)]
    with pytest.raises(DriverError, match="access_lost"):
        async_to_sync(collect)()
    assert calls == [True]
    assert len(checks) == 2
    assert len(client.requests) == 1
    # The second request was reserved, then refused at the access check before it was sent: released, not charged.
    assert _guard_rows() == ["settled", "released"]
