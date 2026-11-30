import copy
import traceback
from types import SimpleNamespace as NS

import pytest
from asgiref.sync import async_to_sync

from django_core_micha.assistant.drivers import anthropic_api, base, openai_api
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.drivers.claude_cli import ClaudeCliDriver
from django_core_micha.assistant.hooks import ProtectedToolPolicy, ProtectedToolResult, ToolSpec
from django_core_micha.extraction import cost_guard


class AnthropicStream:
    def __init__(self, number, calls):
        self.number, self.calls = number, calls

    async def __aenter__(self): return self
    async def __aexit__(self, *_): pass
    def __aiter__(self):
        async def events():
            if False: yield None
        return events()

    @property
    def text_stream(self):
        return self.__aiter__()

    async def get_final_message(self):
        content = ([{"type": "tool_use", "id": str(self.number), "name": "lookup", "input": {}}]
                   if self.number <= self.calls else [])
        return NS(content=content, usage=NS(input_tokens=1, output_tokens=1))


class FakeProvider:
    def __init__(self, kind, calls=2):
        self.kind, self.calls, self.requests = kind, calls, []
        self.messages = NS(stream=self.anthropic)
        self.responses = NS(create=self.openai)

    def anthropic(self, **request):
        self.requests.append(copy.deepcopy(request))
        return AnthropicStream(len(self.requests), self.calls)

    async def openai(self, **request):
        self.requests.append(copy.deepcopy(request))
        number = len(self.requests)
        async def events():
            if number <= self.calls:
                item = NS(type="function_call", id=str(number), call_id=str(number), name="lookup", arguments="{}")
                yield NS(type="response.output_item.added", item=item)
            yield NS(type="response.completed", response=NS(usage=NS(input_tokens=1, output_tokens=1), output=[]))
        return events()


@pytest.fixture(autouse=True)
def accounting(monkeypatch):
    monkeypatch.setattr(base, "_reserve", lambda *args: None)
    monkeypatch.setattr(openai_api, "_reserve", lambda *args: None)
    monkeypatch.setattr(cost_guard, "settle_reservation", lambda **kwargs: None)
    monkeypatch.setattr(openai_api, "settle_reservation", lambda **kwargs: None)
    monkeypatch.setattr(base, "release_unstarted", lambda *args: None)
    monkeypatch.setattr(openai_api, "release_unstarted", lambda *args: None)


def run(driver, tool, policy):
    async def collect():
        return [event async for event in driver.stream(model="test", messages=[], tools=[tool],
            user=NS(pk=1), chat=NS(pk=2), protected_policy=policy)]
    return async_to_sync(collect)()


@pytest.mark.parametrize("kind", ["anthropic", "openai"])
@pytest.mark.parametrize("failure", ["first", "later", "error", "unverifiable", "none"])
def test_each_outbound_request_reauthorizes_all_protected_results(kind, failure, caplog):
    client = FakeProvider(kind)
    driver = anthropic_api.AnthropicDriver(client) if kind == "anthropic" else openai_api.OpenAIDriver(client)
    lookups, checks = [], []
    def lookup(user, chat, arguments, trust):
        lookups.append(len(lookups) + 1)
        if failure == "unverifiable":
            return ("synthetic protected content", [])
        return ProtectedToolResult(f"synthetic protected content {lookups[-1]}", [],
                                   (f"server-only-reference-{lookups[-1]}",))
    def authorize(user, chat, results):
        checks.append(results)
        assert user.pk == 1 and chat.pk == 2
        if failure == "error": raise ValueError("synthetic protected content")
        return not (failure == "first" or (failure == "later" and len(results) == 2))
    tool = ToolSpec("lookup", "Lookup", "Lookup", {}, lookup)
    policy = ProtectedToolPolicy(frozenset({"lookup"}), authorize)
    if failure == "none":
        run(driver, tool, policy)
        assert len(client.requests) == 3
        assert checks == [(('lookup', ('server-only-reference-1',)),),
                          (('lookup', ('server-only-reference-1',)),
                           ('lookup', ('server-only-reference-2',)))]
        assert "synthetic protected content 1" in str(client.requests[2])
        assert "synthetic protected content 2" in str(client.requests[2])
        for request in client.requests:
            assert "server-only-reference-" not in str(request)
            assert "references" not in str(request)
            assert "provenance" not in str(request)
    else:
        with pytest.raises(DriverError, match="access_lost") as caught:
            run(driver, tool, policy)
        assert len(client.requests) == (2 if failure == "later" else 1)
        if failure == "later":
            assert len(checks[-1]) == 2
            assert "synthetic protected content 1" in str(client.requests[1])
            assert "synthetic protected content 2" not in str(client.requests[1])
        assert "synthetic protected content" not in caplog.text
        assert "synthetic protected content" not in "".join(traceback.format_exception(caught.value))


@pytest.mark.parametrize("kind", ["anthropic", "openai"])
@pytest.mark.parametrize("enabled", [False, True])
def test_unprotected_tools_keep_existing_behavior(kind, enabled):
    client = FakeProvider(kind, calls=1)
    driver = anthropic_api.AnthropicDriver(client) if kind == "anthropic" else openai_api.OpenAIDriver(client)
    tool = ToolSpec("lookup", "Lookup", "Lookup", {}, lambda *args: ("ordinary", []))
    policy = ProtectedToolPolicy(frozenset({"other"}), lambda *_: pytest.fail("unexpected authorization")) if enabled else None
    run(driver, tool, policy)
    assert len(client.requests) == 2 and "ordinary" in str(client.requests[1])


@pytest.mark.parametrize("kind", ["anthropic", "openai"])
@pytest.mark.parametrize("outcome", [True, False, 1, "yes", "error"])
def test_async_authorization_requires_literal_true(kind, outcome, caplog):
    client = FakeProvider(kind, calls=1)
    driver = anthropic_api.AnthropicDriver(client) if kind == "anthropic" else openai_api.OpenAIDriver(client)
    tool = ToolSpec("lookup", "Lookup", "Lookup", {},
                    lambda *_: ProtectedToolResult("synthetic secret", [], (1,)))

    async def authorize(*_):
        if outcome == "error":
            raise ValueError("synthetic secret")
        return outcome

    policy = ProtectedToolPolicy(frozenset({"lookup"}), authorize)
    if outcome is True:
        run(driver, tool, policy)
        assert len(client.requests) == 2
    else:
        with pytest.raises(DriverError, match="access_lost") as caught:
            run(driver, tool, policy)
        assert len(client.requests) == 1
        assert "synthetic secret" not in caplog.text
        assert "synthetic secret" not in "".join(traceback.format_exception(caught.value))


@pytest.mark.parametrize("kind", ["anthropic", "openai"])
def test_unverifiable_prebuilt_tool_history_is_not_sent(kind):
    client = FakeProvider(kind)
    driver = anthropic_api.AnthropicDriver(client) if kind == "anthropic" else openai_api.OpenAIDriver(client)
    policy = ProtectedToolPolicy(frozenset({"lookup"}), lambda *_: True)
    history = ([{"role": "user", "content": [{"type": "tool_result", "content": "synthetic protected content"}]}]
               if kind == "anthropic" else [{"type": "function_call_output", "output": "synthetic protected content"}])
    async def collect():
        return [event async for event in driver.stream(model="test", messages=history, protected_policy=policy)]
    with pytest.raises(DriverError, match="access_lost"):
        async_to_sync(collect)()
    assert client.requests == []


@pytest.mark.parametrize("tools,session", [(["lookup"], None), ([], "old-session"), (["lookup"], "old-session")])
def test_cli_rejects_protected_tool_or_existing_session_before_start(tools, session):
    policy = ProtectedToolPolicy(frozenset({"lookup"}), lambda *_: True)
    specs = [ToolSpec(name, name, name, {}, lambda *_: ("", [])) for name in tools]
    async def collect():
        return [event async for event in ClaudeCliDriver().stream(prompt="hello", tools=specs,
            session_id=session, protected_policy=policy)]
    with pytest.raises(DriverError, match="unavailable"):
        async_to_sync(collect)()


def test_ordinary_cli_reaches_existing_configuration_check(monkeypatch):
    monkeypatch.setattr("django_core_micha.assistant.drivers.claude_cli.shutil.which", lambda _: None)
    async def collect():
        return [event async for event in ClaudeCliDriver().stream(prompt="hello")]
    with pytest.raises(DriverError, match="not_configured"):
        async_to_sync(collect)()


def test_fresh_cli_without_protected_tools_remains_eligible(monkeypatch):
    monkeypatch.setattr("django_core_micha.assistant.drivers.claude_cli.shutil.which", lambda _: None)
    policy = ProtectedToolPolicy(frozenset({"lookup"}), lambda *_: True)
    async def collect():
        return [event async for event in ClaudeCliDriver().stream(prompt="hello", protected_policy=policy)]
    with pytest.raises(DriverError, match="not_configured"):
        async_to_sync(collect)()

@pytest.mark.parametrize("kind", ["anthropic", "openai"])
def test_protected_result_without_references_is_not_sent(kind):
    client = FakeProvider(kind, calls=1)
    driver = anthropic_api.AnthropicDriver(client) if kind == "anthropic" else openai_api.OpenAIDriver(client)
    tool = ToolSpec("lookup", "Lookup", "Lookup", {},
                    lambda *_: ProtectedToolResult("synthetic secret", [], None))
    policy = ProtectedToolPolicy(frozenset({"lookup"}), lambda *_: pytest.fail("unexpected authorization"))
    with pytest.raises(DriverError, match="access_lost"):
        run(driver, tool, policy)
    assert len(client.requests) == 1
    assert "synthetic secret" not in str(client.requests)


@pytest.mark.parametrize("invalid", [
    object(),
    ProtectedToolPolicy({"lookup"}, lambda *_: True),
    ProtectedToolPolicy(frozenset(), lambda *_: True),
    ProtectedToolPolicy(frozenset({""}), lambda *_: True),
    ProtectedToolPolicy(frozenset({"lookup"}), None),
])
def test_malformed_protected_policy_hook_fails_closed(monkeypatch, invalid):
    from django_core_micha.assistant import hooks
    monkeypatch.setattr(hooks, "_hook", lambda _: lambda chat: invalid)
    with pytest.raises(ValueError, match="invalid_protected_tool_policy"):
        hooks.protected_tool_policy(NS())


def test_failing_protected_policy_hook_fails_closed_without_exposing_error(monkeypatch):
    from django_core_micha.assistant import hooks
    def failing_hook(chat):
        raise RuntimeError("synthetic secret")
    monkeypatch.setattr(hooks, "_hook", lambda _: failing_hook)
    with pytest.raises(ValueError, match="invalid_protected_tool_policy") as caught:
        hooks.protected_tool_policy(NS())
    assert "synthetic secret" not in "".join(traceback.format_exception(caught.value))
