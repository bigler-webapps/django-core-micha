import asyncio
import json
from types import SimpleNamespace as NS

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant.drivers import claude_cli
from django_core_micha.assistant.hooks import ToolResult, ToolSpec
from django_core_micha.assistant.tests.test_cli_pre_init import _cli_proc
from django_core_micha.assistant.tool_validity import NOTICE

from .release_support import CLAUDE_MODEL, release  # noqa: F401


@pytest.mark.django_db
@pytest.mark.parametrize('mode', ['valid', 'revoked', 'raises', 'unreferenced', 'missing'])
def test_cli_bridge_checks_result_before_delivery(monkeypatch, tmp_path, release, mode):
    release(models=[CLAUDE_MODEL])
    user = get_user_model().objects.create_user(username='bridge-user')
    monkeypatch.setattr(claude_cli.shutil, 'which', lambda _: 'claude')
    checks, answers, references = [], [], []
    def check(chat, user, refs):
        checks.append(list(refs))
        if mode == 'raises':
            raise ValueError('unavailable')
        return [mode == 'valid' for _ in refs]
    result = ('synthetic text', []) if mode == 'unreferenced' else ToolResult('synthetic text', [], 'private-ref')
    tool = ToolSpec('lookup', 'Lookup', '', {}, lambda *_: result)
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
                chat=NS(pk='chat'), user=user, validity_references=references)]
    # `missing`: the app declares no validity hook, so a referenced result can never be shown to be valid.
    hook = None if mode == 'missing' else check
    with override_settings(DCM_ASSISTANT_CLI_ROOT=tmp_path, DCM_ASSISTANT_TOOL_RESULT_VALIDITY=hook):
        async_to_sync(run)()
    assert answers == [{'status': 'ok', 'content': NOTICE if mode in ('revoked', 'raises', 'missing') else 'synthetic text'}]
    assert 'private-ref' not in json.dumps(answers)
    assert references == ([] if mode == 'unreferenced' else ['private-ref'])
    assert checks == ([] if mode in ('unreferenced', 'missing') else [['private-ref']])
    assert list(AIGuardReservation.objects.values_list('status', flat=True)) == ['settled']
