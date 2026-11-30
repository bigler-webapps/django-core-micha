import json

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

from django_core_micha.assistant.models import AssistantChat, AssistantTurn

pytestmark = pytest.mark.django_db

@pytest.fixture(autouse=True)
def catalogue():
    with override_settings(DCM_ASSISTANT_CATALOGUE=[
        {"driver":"claude_cli","model":"claude-test","name":"CLI","efforts":["low","medium","high","max"],"billing":"subscription","default":True},
        {"driver":"openai_api","model":"model","name":"API","efforts":["low","medium","high","max"],"billing":"pay_per_use"},
    ]): yield

@pytest.fixture
def user(): return get_user_model().objects.create_user(username="session-user", password="secret")

@pytest.fixture
def chat(user): return AssistantChat.objects.create(owner=user,selected_driver="claude_cli",selected_model="claude-test")

def _run(monkeypatch,chat,user,driver,frames):
    from django_core_micha.assistant import turns
    monkeypatch.setattr(turns,"resolve_credential",lambda *_:("credential","deployment"))
    monkeypatch.setattr(turns,"build_system_prompt",lambda _:"system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda chat: [])
    monkeypatch.setattr(turns,"_make_driver",lambda *_:driver)
    async def emit(frame): frames.append(frame)
    async def run(): return await turns.run_turn(chat,user,"question",emit)
    return async_to_sync(run)

def _session_file(chat,tmp_path,reference="stored"):
    chat.session_driver="claude_cli"; chat.session_reference=reference; chat.save()
    project=tmp_path/str(chat.pk)/"config"/"projects"/"project-a"; project.mkdir(parents=True)
    (project/f"{reference}.jsonl").write_text("{}\n",encoding="utf-8")

@pytest.mark.parametrize("reason",["tokens","version"])
def test_session_threshold_and_prompt_version_force_fresh_session(monkeypatch,chat,user,tmp_path,reason):
    _session_file(chat,tmp_path)
    chat.session_tokens=100; chat.session_prompt_version="old"; chat.save()
    seen=[]
    class Driver:
        async def stream(self,**kwargs):
            seen.append(kwargs); yield {"type":"delta","text":"answer"}; yield {"type":"usage","usage":{"input_tokens":7}}; yield {"type":"session","session_id":"fresh"}
    frames=[]
    limits={"session_rebuild_tokens":10} if reason=="tokens" else {}
    version=None if reason=="tokens" else "new"
    with override_settings(DCM_ASSISTANT_CLI_ROOT=tmp_path,DCM_ASSISTANT_PROMPT_VERSION=version,DCM_ASSISTANT_LIMITS=limits):
        _run(monkeypatch,chat,user,Driver(),frames)()
    assert seen[0]["session_id"] is None
    assert any(f.get("code")=="history_rebuilt" for f in frames)
    chat.refresh_from_db()
    assert chat.session_tokens == 7
    if reason=="version": assert chat.session_prompt_version == "new"

def test_resumed_session_accumulates_input_tokens(monkeypatch,chat,user,tmp_path):
    _session_file(chat,tmp_path); chat.session_tokens=4; chat.save()
    seen=[]
    class Driver:
        async def stream(self,**kwargs): seen.append(kwargs); yield {"type":"usage","usage":{"input_tokens":3}}; yield {"type":"session","session_id":"stored"}
    with override_settings(DCM_ASSISTANT_CLI_ROOT=tmp_path,
                           DCM_ASSISTANT_PROTECTED_TOOL_POLICY=_former_policy):
        _run(monkeypatch,chat,user,Driver(),[])()
    assert seen[0]["session_id"] == "stored"
    chat.refresh_from_db(); assert chat.session_tokens == 7

def test_history_budget_trims_oldest_turns_and_emits_notice(monkeypatch,user):
    chat=AssistantChat.objects.create(owner=user,selected_driver="openai_api",selected_model="model")
    for seq in range(1,4):
        AssistantTurn.objects.create(chat=chat,sequence=seq,user_text=("old-question-"+str(seq))*3,assistant_text=("old-answer-"+str(seq))*3,state="completed")
    seen={}
    class Driver:
        async def stream(self,**kwargs): seen.update(kwargs); yield {"type":"delta","text":"ok"}
    frames=[]
    with override_settings(DCM_ASSISTANT_LIMITS={"max_prompt_bytes":250}): _run(monkeypatch,chat,user,Driver(),frames)()
    notice=next(frame for frame in frames if frame.get("code")=="history_trimmed")
    assert notice["left_out"] == 2
    assert seen["messages"][-1]["content"] == "question"
    assert len(seen["messages"]) < 7


def _former_policy(_chat):
    # The removed hook returned this policy when the old implementation was present.
    from django_core_micha.assistant import hooks
    policy = getattr(hooks, "ProtectedToolPolicy", None)
    return policy(frozenset({"lookup"}), lambda *_: False) if policy else None


@pytest.mark.parametrize("kind", ["anthropic", "openai"])
def test_lookup_continues_with_former_policy_setting(monkeypatch, user, kind):
    from django_core_micha.assistant import turns
    from django_core_micha.assistant.drivers import anthropic_api, base, openai_api
    from django_core_micha.assistant.drivers.base import DriverError
    from django_core_micha.assistant.hooks import ToolSpec
    from django_core_micha.assistant.tests.test_lookup_authorization import Provider
    from django_core_micha.extraction import cost_guard

    for module in (base, openai_api):
        monkeypatch.setattr(module, "_reserve", lambda *args: None)
        monkeypatch.setattr(module, "release_unstarted", lambda *args: None)
    monkeypatch.setattr(cost_guard, "settle_reservation", lambda **kwargs: None)
    monkeypatch.setattr(openai_api, "settle_reservation", lambda **kwargs: None)
    client = Provider()
    driver = anthropic_api.AnthropicDriver(client) if kind == "anthropic" else openai_api.OpenAIDriver(client)
    route = "anthropic_api" if kind == "anthropic" else "openai_api"
    chat = AssistantChat.objects.create(owner=user, selected_driver=route, selected_model="model")
    calls = []
    def lookup(*_):
        calls.append(True)
        if len(calls) == 3:
            raise DriverError("access_lost")
        return f"authorized result {len(calls)}", []
    monkeypatch.setattr(turns, "tools_for_chat", lambda _: [ToolSpec("lookup", "Lookup", "Lookup", {}, lookup)])
    monkeypatch.setattr(turns, "resolve_credential", lambda *_: ("credential", "deployment"))
    monkeypatch.setattr(turns, "build_system_prompt", lambda _: "system")
    monkeypatch.setattr(turns, "_make_driver", lambda *_: driver)
    entry = {"driver": route, "model": "model", "name": "API", "efforts": ["medium"],
             "billing": "pay_per_use", "default": True}
    async def emit(_): pass
    async def run():
        return await turns.run_turn(chat, user, "question", emit)
    with override_settings(DCM_ASSISTANT_CATALOGUE=[entry],
                           DCM_ASSISTANT_PROTECTED_TOOL_POLICY=_former_policy):
        with pytest.raises(DriverError, match="access_lost"):
            async_to_sync(run)()
    assert len(calls) == 3
    assert len(client.requests) == 3
    assert "authorized result 1" in str(client.requests[1])
    assert "authorized result 1" in str(client.requests[2])
    assert "authorized result 2" in str(client.requests[2])
