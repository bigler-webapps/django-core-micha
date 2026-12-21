import asyncio
import copy
import json
from types import SimpleNamespace as NS

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant.hooks import ToolResult, ToolSpec
from django_core_micha.assistant.tool_validity import NOTICE, valid_references
from django_core_micha.assistant.drivers import anthropic_api, openai_api
from django_core_micha.assistant.tests.test_provider_execution import (  # noqa: F401
    _AnthropicStream, released,
)

from .release_support import CLAUDE_MODEL, release, superuser  # noqa: F401


@pytest.mark.parametrize("route", ["openai", "anthropic"])
@pytest.mark.parametrize("mode", ["revoke", "valid", "raises"])
def test_provider_rechecks_each_continuation(released, route, mode):
    user = get_user_model().objects.create_user(username="validity-provider")
    calls = []
    def handler(*_):
        calls.append(1)
        return ToolResult("synthetic secret", [], "ref") if len(calls) == 1 else ("public result", [])
    tool = ToolSpec("lookup", "Lookup", "", {"type": "object"}, handler)
    checks = []
    def check(chat, user, refs):
        checks.append(refs)
        if mode == "raises":
            raise ValueError()
        return [mode == "valid" or len(checks) == 1 for _ in refs]
    if route == "openai":
        client = NS(requests=[])
        async def create(**kwargs):
            client.requests.append(copy.deepcopy(kwargs))
            n = len(client.requests)
            async def events():
                output = []
                if n <= 2:
                    item = NS(type="function_call", id=f"item{n}", call_id=f"call{n}", name="lookup", arguments="{}")
                    yield NS(type="response.output_item.added", item=item)
                    output = [item]
                yield NS(type="response.completed", response=NS(usage=NS(input_tokens=1, output_tokens=1), output=output))
            return events()
        client.responses = NS(create=create)
        provider = openai_api.OpenAIDriver(client)
    else:
        class Messages:
            def stream(self, **kwargs):
                client.requests.append(copy.deepcopy(kwargs))
                n = len(client.requests)
                content = ([NS(type="tool_use", id=f"t{n}", name="lookup", input={})]
                    if n <= 2 else [NS(type="text", text="done")])
                stream = _AnthropicStream([], NS(content=content, usage=NS(input_tokens=1, output_tokens=1), stop_reason="end_turn"))
                async def texts():
                    if False:
                        yield ""
                stream.text_stream = texts()
                return stream
        client = NS(requests=[], messages=Messages())
        provider = anthropic_api.AnthropicDriver(client)
    async def run():
        with override_settings(DCM_ASSISTANT_TOOL_RESULT_VALIDITY=check):
            return [e async for e in provider.stream(model="synthetic-model", messages=[{"role":"user", "content":"hello"}], tools=[tool], user=user, chat=NS(pk=1))]
    async_to_sync(run)()
    assert len(client.requests) == 3
    third = json.dumps(client.requests[2])
    assert "public result" in third
    assert ("synthetic secret" in third) == (mode == "valid")
    assert (NOTICE in third) == (mode != "valid")
    second = json.dumps(client.requests[1])
    assert ("synthetic secret" in second) == (mode != "raises")
    # Every provider request of the continuation chain was reserved on the guard and settled with its usage.
    assert list(AIGuardReservation.objects.values_list("status", flat=True)) == ["settled"] * 3


@pytest.mark.parametrize("answer", [None, [], [1], [True, False], "yes"])
def test_invalid_hook_answers_fail_closed(answer):
    with override_settings(DCM_ASSISTANT_TOOL_RESULT_VALIDITY=lambda *_: answer):
        assert async_to_sync(valid_references)(None, None, ["ref"]) == [False]


@pytest.mark.django_db
@pytest.mark.parametrize("valid", [True, False])
def test_cli_resume_or_rebuild_rechecks_stored_references(monkeypatch, tmp_path, release, valid):
    from django_core_micha.assistant import turns
    from django_core_micha.assistant.models import AssistantChat, AssistantTurn
    from django_core_micha.assistant.tests.test_cli_pre_init import _run_turn
    release(models=[CLAUDE_MODEL], operator_subscription=True)
    user = superuser("reference-user")
    chat = AssistantChat.objects.create(owner=user, selected_driver="claude_cli", selected_model=CLAUDE_MODEL,
        selected_effort="medium", session_driver="claude_cli", session_reference="old-session",
        session_source_id="subscription")
    prior = AssistantTurn.objects.create(chat=chat, sequence=1, user_text="earlier", assistant_text="answer",
        state="completed", driver="claude_cli", tool_trace=[{"name": "lookup", "content": "synthetic secret"}], tool_validity_references=["ref"])
    project = tmp_path / str(chat.pk) / "config" / "projects" / "project"
    project.mkdir(parents=True)
    (project / "old-session.jsonl").write_text("{}", encoding="utf-8")
    seen = []
    class Driver:
        async def stream(self, **kwargs):
            seen.append(kwargs)
            kwargs["validity_references"].append("new-ref")
            yield {"type": "delta", "text": "done"}
            yield {"type": "session", "session_id": "new-session"}
    with override_settings(DCM_ASSISTANT_CLI_ROOT=tmp_path,
            DCM_ASSISTANT_TOOL_RESULT_VALIDITY=lambda c, u, refs: [valid if ref == "ref" else True for ref in refs]):
        async_to_sync(_run_turn(turns, monkeypatch, Driver(), chat, user, []))()
    assert bool(seen[0]["session_id"]) == valid
    if not valid:
        assert "earlier" in json.dumps(seen[0]["messages"])
        assert "synthetic secret" not in json.dumps([seen[0]["messages"], seen[0]["prompt"]])
    stored = AssistantTurn.objects.get(chat=chat, sequence=2).tool_validity_references
    assert stored == (["ref", "new-ref"] if valid else ["new-ref"])
    assert "synthetic secret" not in json.dumps(stored)


@pytest.mark.django_db
def test_cli_running_reference_revocation_cancels(monkeypatch, release):
    from django_core_micha.assistant import turns
    from django_core_micha.assistant.models import AssistantChat, AssistantTurn
    from django_core_micha.assistant.tests.test_cli_pre_init import _run_turn
    release(models=[CLAUDE_MODEL], operator_subscription=True)
    user = superuser("revoked-reference")
    chat = AssistantChat.objects.create(owner=user, selected_driver="claude_cli", selected_model=CLAUDE_MODEL,
        selected_effort="medium", session_source_id="subscription")
    class Driver:
        async def stream(self, **kwargs):
            kwargs["validity_references"].append("ref")
            yield {"type":"init"}
            await asyncio.Event().wait()
    with override_settings(DCM_ASSISTANT_LIMITS={"access_recheck_seconds":1},
            DCM_ASSISTANT_TOOL_RESULT_VALIDITY=lambda c, u, refs: [False for _ in refs]):
        with pytest.raises(turns.AccessLost):
            async_to_sync(_run_turn(turns, monkeypatch, Driver(), chat, user, []))()
    assert AssistantTurn.objects.get(chat=chat).state == "cancelled"
