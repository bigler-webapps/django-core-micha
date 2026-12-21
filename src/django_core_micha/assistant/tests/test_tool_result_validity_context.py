import asyncio
import json
from types import SimpleNamespace as NS

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model

from django_core_micha.assistant import turns
from django_core_micha.assistant.drivers import claude_cli
from django_core_micha.assistant.hooks import ToolResult, ToolSpec
from django_core_micha.assistant.models import AssistantTurn
from django_core_micha.assistant.tests.test_cli_pre_init import _cli_proc, _run_turn
from django_core_micha.assistant.tests.test_provider_execution import released  # noqa: F401
from django_core_micha.assistant.tests.test_tool_result_validity_regressions import (
    MODEL, cli_chat, outputs, provider_with_two_continuations, provider_user,
)
from django_core_micha.assistant.tool_validity import NOTICE

from .release_support import CLAUDE_MODEL, release  # noqa: F401


def configure_hook(settings, mode, chat, user, checks):
    if mode == 'missing':
        if hasattr(settings, 'DCM_ASSISTANT_TOOL_RESULT_VALIDITY'):
            del settings.DCM_ASSISTANT_TOOL_RESULT_VALIDITY
        assert not hasattr(settings, 'DCM_ASSISTANT_TOOL_RESULT_VALIDITY')
        return

    def check(actual_chat, actual_user, refs):
        checks.append((actual_chat, actual_user, list(refs)))
        matches = actual_chat == chat and actual_user == user
        return [matches and len(checks) == 1 for _ in refs]
    settings.DCM_ASSISTANT_TOOL_RESULT_VALIDITY = check


@pytest.mark.parametrize('route', ['openai', 'anthropic'])
@pytest.mark.parametrize('mode', ['context', 'missing'])
def test_provider_continuation_context_and_missing_hook(released, settings, route, mode):
    client, provider = provider_with_two_continuations(route)
    chat, user = NS(pk=202), provider_user('context-user')
    checks = []
    configure_hook(settings, mode, chat, user, checks)
    results = iter([ToolResult('synthetic secret', [], 'ref'), ('public', [])])
    tool = ToolSpec('lookup', 'Lookup', '', {'type': 'object'}, lambda *_: next(results))

    async def run():
        return [event async for event in provider.stream(
            model=MODEL, messages=[{'role': 'user', 'content': 'hello'}],
            tools=[tool], user=user, chat=chat)]
    async_to_sync(run)()
    assert outputs(client.requests[1], route) == [NOTICE if mode == 'missing' else 'synthetic secret']
    assert outputs(client.requests[2], route) == [NOTICE, 'public']
    if mode == 'context':
        assert checks == [(chat, user, ['ref']), (chat, user, ['ref'])]


@pytest.mark.django_db
@pytest.mark.parametrize('mode', ['context_valid', 'context_revoked', 'missing'])
def test_cli_resume_context_and_missing_hook(monkeypatch, tmp_path, settings, release, mode):
    user, chat = cli_chat(release, 'resume-context')
    chat.session_driver, chat.session_reference = 'claude_cli', 'old-session'
    chat.save()
    AssistantTurn.objects.create(chat=chat, sequence=1, user_text='earlier', assistant_text='answer',
                                 state='completed', driver='claude_cli', tool_validity_references=['ref'])
    project = tmp_path / str(chat.pk) / 'config' / 'projects' / 'project'
    project.mkdir(parents=True)
    (project / 'old-session.jsonl').write_text('{}', encoding='utf-8')
    checks, seen = [], []
    configure_hook(settings, mode, chat, user, checks)
    if mode.startswith('context'):
        def check(actual_chat, actual_user, refs):
            checks.append((actual_chat, actual_user, list(refs)))
            return [actual_chat == chat and actual_user == user and mode == 'context_valid' for _ in refs]
        settings.DCM_ASSISTANT_TOOL_RESULT_VALIDITY = check
    settings.DCM_ASSISTANT_CLI_ROOT = tmp_path

    class Driver:
        async def stream(self, **kwargs):
            seen.append(kwargs)
            yield {'type': 'delta', 'text': 'done'}
    async_to_sync(_run_turn(turns, monkeypatch, Driver(), chat, user, []))()
    assert bool(seen[0]['session_id']) == (mode == 'context_valid')
    if mode != 'context_valid':
        assert 'earlier' in json.dumps(seen[0]['messages'])
    if mode.startswith('context'):
        assert checks and all(call == (chat, user, ['ref']) for call in checks)


@pytest.mark.django_db
@pytest.mark.parametrize('mode', ['context_valid', 'context_revoked', 'missing'])
def test_cli_bridge_context_and_missing_hook(monkeypatch, tmp_path, settings, release, mode):
    release(models=[CLAUDE_MODEL])
    monkeypatch.setattr(claude_cli.shutil, 'which', lambda _: 'claude')
    chat, user = NS(pk='chat'), get_user_model().objects.create_user(username='bridge-context-user')
    checks, answers, references = [], [], []
    configure_hook(settings, mode, chat, user, checks)
    if mode.startswith('context'):
        def check(actual_chat, actual_user, refs):
            checks.append((actual_chat, actual_user, list(refs)))
            return [actual_chat == chat and actual_user == user and mode == 'context_valid' for _ in refs]
        settings.DCM_ASSISTANT_TOOL_RESULT_VALIDITY = check
    settings.DCM_ASSISTANT_CLI_ROOT = tmp_path
    tool = ToolSpec('lookup', 'Lookup', '', {}, lambda *_: ToolResult('synthetic secret', [], 'ref'))

    async def factory(*args, **kwargs):
        config = json.loads((tmp_path / 'chat' / 'bridge.json').read_text(encoding='utf-8'))
        host, port = config['endpoint'].removeprefix('tcp:').rsplit(':', 1)
        reader, writer = await asyncio.open_connection(host, int(port))
        writer.write((json.dumps({'nonce': config['nonce'], 'name': 'lookup', 'arguments': {}}) + '\n').encode())
        await writer.drain()
        answers.append(json.loads(await reader.readline()))
        writer.close()
        await writer.wait_closed()
        rows = [{'type': 'system', 'subtype': 'init', 'tools': ['mcp__dcm_tools__lookup'],
                 'mcp_servers': [{'name': 'dcm_tools', 'status': 'connected'}]}, {'type': 'result'}]
        return _cli_proc([(json.dumps(row) + '\n').encode() for row in rows])

    driver = claude_cli.ClaudeCliDriver(process_factory=factory, kill_tree=lambda _: None)
    async def run():
        return [event async for event in driver.stream(prompt='p', model=CLAUDE_MODEL, tools=[tool], credential='token',
                chat=chat, user=user, validity_references=references)]
    async_to_sync(run)()
    assert answers == [{'status': 'ok', 'content': 'synthetic secret' if mode == 'context_valid' else NOTICE}]
    assert references == ['ref']
    if mode.startswith('context'):
        assert checks == [(chat, user, ['ref'])]
