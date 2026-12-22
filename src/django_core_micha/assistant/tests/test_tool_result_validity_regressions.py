import copy
import json
from types import SimpleNamespace as NS

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model

from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant import turns
from django_core_micha.assistant.disclosure import DisclosureSession, ProtectedPayload
from django_core_micha.assistant.drivers import anthropic_api, base, openai_api
from django_core_micha.assistant.hooks import AfterTurnResult, ToolResult, ToolSpec
from django_core_micha.assistant.models import AssistantChat, AssistantTurn
from django_core_micha.assistant.tool_validity import NOTICE
from django_core_micha.assistant.tests.test_cli_pre_init import _run_turn
from django_core_micha.assistant.tests.test_protected_provider_disclosure import (  # noqa: F401
    CapturingProvider, SYNTHETIC_ACCOUNT, SYNTHETIC_BIRTH_DATE, protected_setup,
)

from .release_support import (  # noqa: F401
    CLAUDE_MODEL, OPENAI_MODEL, AnthropicStream as _AnthropicStream, model_row, release, released, superuser,
)

MODEL = 'synthetic-model'  # the model the ``released`` fixture releases and prices


@pytest.fixture
def no_validity_calls(settings):
    calls = []
    def forbidden(*args):
        calls.append(args)
        raise AssertionError('validity hook called without references')
    settings.DCM_ASSISTANT_TOOL_RESULT_VALIDITY = forbidden
    return calls


def provider_user(username='provider-user'):
    return get_user_model().objects.create_user(username=username)


def provider_with_two_continuations(route):
    client = NS(requests=[])
    if route == 'openai':
        async def create(**kwargs):
            client.requests.append(copy.deepcopy(kwargs))
            n = len(client.requests)
            async def events():
                output = []
                if n <= 2:
                    item = NS(type='function_call', id=f'item{n}', call_id=f'call{n}', name='lookup', arguments='{}')
                    yield NS(type='response.output_item.added', item=item)
                    output = [item]
                yield NS(type='response.completed', response=NS(usage=NS(input_tokens=1, output_tokens=1), output=output))
            return events()
        client.responses = NS(create=create)
        return client, openai_api.OpenAIDriver(client)

    class Messages:
        def stream(self, **kwargs):
            client.requests.append(copy.deepcopy(kwargs))
            n = len(client.requests)
            content = [NS(type='tool_use', id=f't{n}', name='lookup', input={})] if n <= 2 else [NS(type='text', text='done')]
            stream = _AnthropicStream([], NS(content=content, usage=NS(input_tokens=1, output_tokens=1), stop_reason='end_turn'))
            async def texts():
                if False:
                    yield ''
            stream.text_stream = texts()
            return stream
    client.messages = Messages()
    return client, anthropic_api.AnthropicDriver(client)


def outputs(request, route):
    if route == 'openai':
        return [row['output'] for row in request['input'] if row.get('type') == 'function_call_output']
    return [block['content'] for row in request['messages'] if isinstance(row.get('content'), list)
            for block in row['content'] if isinstance(block, dict) and block.get('type') == 'tool_result']


def run_provider(provider, handler):
    tool = ToolSpec('lookup', 'Lookup', '', {'type': 'object'}, handler)
    user = provider_user()
    async def run():
        return [event async for event in provider.stream(model=MODEL, messages=[{'role': 'user', 'content': 'hello'}],
                tools=[tool], user=user, chat=NS(pk=1))]
    return async_to_sync(run)()


@pytest.mark.parametrize('route', ['openai', 'anthropic'])
def test_unreferenced_results_survive_every_continuation(released, no_validity_calls, route):
    client, provider = provider_with_two_continuations(route)
    results = iter(['first public result', 'second public result'])
    run_provider(provider, lambda *_: (next(results), []))
    assert len(client.requests) == 3
    assert outputs(client.requests[1], route) == ['first public result']
    assert outputs(client.requests[2], route) == ['first public result', 'second public result']
    assert no_validity_calls == []


def test_mixed_referenced_and_plain_results_only_revokes_referenced(released, settings):
    client, provider = provider_with_two_continuations('openai')
    results = iter([ToolResult('revoked synthetic', [], 'ref-1'), ('public synthetic', [])])
    checks = []
    def check(chat, user, refs):
        checks.append(list(refs))
        return [len(checks) == 1 for _ in refs]
    settings.DCM_ASSISTANT_TOOL_RESULT_VALIDITY = check
    run_provider(provider, lambda *_: next(results))
    assert outputs(client.requests[1], 'openai') == ['revoked synthetic']
    assert outputs(client.requests[2], 'openai') == [NOTICE, 'public synthetic']
    assert checks == [['ref-1'], ['ref-1']]


@pytest.mark.parametrize('route', ['openai', 'anthropic'])
def test_a_missing_hook_withholds_a_referenced_result_in_every_continuation(released, settings, route):
    # The app declares no validity hook: a referenced result can never be shown to be valid, a plain one is unaffected.
    settings.DCM_ASSISTANT_TOOL_RESULT_VALIDITY = None
    client, provider = provider_with_two_continuations(route)
    results = iter([ToolResult('first synthetic', [], 'ref-1'), ('public synthetic', [])])
    run_provider(provider, lambda *_: next(results))
    assert len(client.requests) == 3
    assert outputs(client.requests[1], route) == [NOTICE]
    assert outputs(client.requests[2], route) == [NOTICE, 'public synthetic']
    assert 'first synthetic' not in json.dumps(client.requests)


def cli_chat(release, username):
    """A chat of a superuser on the subscription route (``claude_cli``), the route being open in the release."""
    release(models=[CLAUDE_MODEL], operator_subscription=True)
    user = superuser(username)
    chat = AssistantChat.objects.create(owner=user, selected_driver='claude_cli', selected_model=CLAUDE_MODEL,
                                       selected_effort='medium', session_source_id='subscription')
    return user, chat


@pytest.mark.django_db
def test_cli_stores_reference_without_tool_text(monkeypatch, settings, release):
    user, chat = cli_chat(release, 'stored-tool-reference')
    tool = ToolSpec('lookup', 'Lookup', '', {}, lambda *_: ToolResult('synthetic secret text', [], 'ref-1'))
    class Driver:
        async def stream(self, **kwargs):
            await base.invoke_tool(tool, user, chat, {}, None, validity_references=kwargs['validity_references'])
            yield {'type': 'delta', 'text': 'done'}
    settings.DCM_ASSISTANT_TOOL_RESULT_VALIDITY = lambda c, u, refs: [True for _ in refs]
    row = async_to_sync(_run_turn(turns, monkeypatch, Driver(), chat, user, []))()
    row.refresh_from_db()
    assert row.state == 'completed'
    assert row.tool_validity_references == ['ref-1']
    for field in ('tool_validity_references', 'tool_trace', 'usage'):
        assert 'synthetic secret text' not in json.dumps(getattr(row, field))


@pytest.mark.django_db
def test_cli_resumes_without_references_or_hook(monkeypatch, tmp_path, settings, release, no_validity_calls):
    user, chat = cli_chat(release, 'empty-tool-references')
    chat.session_driver = 'claude_cli'
    chat.session_reference = 'old-session'
    chat.save()
    AssistantTurn.objects.create(chat=chat, sequence=1, user_text='earlier', assistant_text='answer',
                                 state='completed', driver='claude_cli', tool_validity_references=[])
    project = tmp_path / str(chat.pk) / 'config' / 'projects' / 'project'
    project.mkdir(parents=True)
    (project / 'old-session.jsonl').write_text('{}', encoding='utf-8')
    seen = []
    class Driver:
        async def stream(self, **kwargs):
            seen.append(kwargs)
            yield {'type': 'delta', 'text': 'done'}
    settings.DCM_ASSISTANT_CLI_ROOT = tmp_path
    async_to_sync(_run_turn(turns, monkeypatch, Driver(), chat, user, []))()
    assert seen[0]['session_id'] == 'old-session'
    assert no_validity_calls == []


@pytest.mark.django_db
def test_cli_rebuilds_instead_of_resuming_when_the_hook_is_missing(monkeypatch, tmp_path, settings, release):
    user, chat = cli_chat(release, 'missing-hook-session')
    chat.session_driver = 'claude_cli'
    chat.session_reference = 'old-session'
    chat.save()
    AssistantTurn.objects.create(chat=chat, sequence=1, user_text='earlier', assistant_text='answer',
                                 state='completed', driver='claude_cli', tool_validity_references=['ref'])
    project = tmp_path / str(chat.pk) / 'config' / 'projects' / 'project'
    project.mkdir(parents=True)
    (project / 'old-session.jsonl').write_text('{}', encoding='utf-8')
    seen = []
    class Driver:
        async def stream(self, **kwargs):
            seen.append(kwargs)
            yield {'type': 'delta', 'text': 'done'}
    settings.DCM_ASSISTANT_CLI_ROOT = tmp_path
    settings.DCM_ASSISTANT_TOOL_RESULT_VALIDITY = None
    async_to_sync(_run_turn(turns, monkeypatch, Driver(), chat, user, []))()
    # The stored reference cannot be rechecked: the session is not resumed and the history is rebuilt.
    assert not seen[0]['session_id']
    assert 'earlier' in json.dumps(seen[0]['messages'])


@pytest.mark.parametrize('driver_type', [openai_api.OpenAIDriver, anthropic_api.AnthropicDriver])
def test_protected_continuation_retains_masked_content(protected_setup, no_validity_calls, driver_type):
    user, chat = provider_user('protected-continuation'), NS(pk=202)
    session = DisclosureSession(user, chat, workload='chat',
                                route='openai_api' if driver_type is openai_api.OpenAIDriver else 'anthropic_api')
    prompt = ProtectedPayload('test-source', 'seed-release', 'seed-version', {'date': SYNTHETIC_BIRTH_DATE})
    tool = ToolSpec('lookup', 'Read records', '', {}, lambda *_: (
        ProtectedPayload('test-source', 'seed-release', 'seed-version',
                         {'bank_account_number': SYNTHETIC_ACCOUNT, 'amount': 25}), []))
    client = CapturingProvider()
    route = 'openai' if driver_type is openai_api.OpenAIDriver else 'anthropic'
    async def run():
        return [event async for event in driver_type(client).stream(model=OPENAI_MODEL if route == 'openai' else CLAUDE_MODEL,
                user=user, chat=chat, disclosure=session, messages=[{'role': 'user', 'content': prompt}], tools=[tool])]
    async_to_sync(run)()
    assert len(client.requests) == 2
    first = client.requests[0]['input' if route == 'openai' else 'messages']
    assert json.loads(first[0]['content']) == {'date': '[MASKED]'}
    assert json.loads(outputs(client.requests[1], route)[0]) == {'bank_account_number': '[MASKED]', 'amount': 25}
    assert SYNTHETIC_ACCOUNT not in json.dumps(client.requests)
    assert SYNTHETIC_BIRTH_DATE not in json.dumps(client.requests)
    assert no_validity_calls == []


@pytest.mark.django_db
def test_structured_repair_preserves_provider_request(monkeypatch, settings, release, no_validity_calls):
    release(models=[model_row('m', efforts=['low'], default_effort='low')])
    user = get_user_model().objects.create_user(username='repair-no-references')
    chat = AssistantChat.objects.create(owner=user, scope='s', selected_driver='openai_api', selected_model='m', selected_effort='low')
    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda u, s: True
    requests = []
    class Responses:
        async def create(self, **kwargs):
            requests.append(copy.deepcopy(kwargs))
            async def events():
                yield NS(type='response.output_text.delta', delta='draft' if len(requests) == 1 else 'valid')
                yield NS(type='response.completed', response=NS(usage=NS(input_tokens=2, output_tokens=1), output=[]))
            return events()
    monkeypatch.setattr(turns, 'build_system_prompt', lambda chat: 'system')
    monkeypatch.setattr(turns, 'tools_for_chat', lambda chat: [])
    monkeypatch.setattr(turns, '_make_driver', lambda *args: openai_api.OpenAIDriver(NS(responses=Responses())))
    attempts = []
    def after(*args):
        attempts.append(args[-1])
        return AfterTurnResult(repair='Return valid JSON') if len(attempts) == 1 else None
    monkeypatch.setattr(turns, 'process_after_turn', after)
    async def emit(_):
        pass
    row = async_to_sync(turns.run_turn)(chat, user, 'q', emit)
    row.refresh_from_db()
    assert len(requests) == 2
    assert requests[1]['input'][:-2] == requests[0]['input']
    assert requests[1]['input'][-2:] == [{'role': 'assistant', 'content': 'draft'}, {'role': 'user', 'content': 'Return valid JSON'}]
    assert row.assistant_text == 'valid'
    assert no_validity_calls == []
    # The turn and its repair are two provider requests, each settled under the turn's reference.
    assert list(AIGuardReservation.objects.order_by('reference').values_list('reference', 'status')) == [
        (f'chat-turn:{row.pk}:1', 'settled'), (f'chat-turn:{row.pk}:2', 'settled')]

@pytest.mark.parametrize('route', ['openai', 'anthropic'])
@pytest.mark.parametrize('raises', [False, True])
def test_two_references_are_checked_in_order(released, settings, route, raises):
    client, provider = provider_with_two_continuations(route)
    results = iter([ToolResult('first synthetic', [], 'ref-1'), ToolResult('second synthetic', [], 'ref-2')])
    checks = []
    def check(chat, user, refs):
        checks.append(list(refs))
        if raises:
            raise ValueError('unavailable')
        return [ref != 'ref-1' for ref in refs]
    settings.DCM_ASSISTANT_TOOL_RESULT_VALIDITY = check
    run_provider(provider, lambda *_: next(results))
    assert checks[-1] == ['ref-1', 'ref-2']
    assert outputs(client.requests[2], route) == [NOTICE, NOTICE if raises else 'second synthetic']


@pytest.mark.django_db
@pytest.mark.parametrize('failure', [False, True])
def test_revoked_running_session_is_cleared(monkeypatch, tmp_path, settings, release, failure):
    from django_core_micha.assistant.drivers.base import DriverError
    user, chat = cli_chat(release, 'revoked-existing-session')
    chat.session_driver, chat.session_reference = 'claude_cli', 'old-session'
    chat.save()
    project = tmp_path / str(chat.pk) / 'config' / 'projects' / 'project'
    project.mkdir(parents=True)
    (project / 'old-session.jsonl').write_text('{}', encoding='utf-8')
    class Driver:
        async def stream(self, **kwargs):
            assert kwargs['session_id'] == 'old-session'
            kwargs['validity_references'].append('ref')
            yield {'type': 'init'}
            if failure:
                raise DriverError('provider_error')
            await __import__('asyncio').Event().wait()
    settings.DCM_ASSISTANT_CLI_ROOT = tmp_path
    settings.DCM_ASSISTANT_LIMITS = {'access_recheck_seconds': 1}
    settings.DCM_ASSISTANT_TOOL_RESULT_VALIDITY = lambda c, u, refs: [False for _ in refs]
    with pytest.raises((turns.AccessLost, DriverError)):
        async_to_sync(_run_turn(turns, monkeypatch, Driver(), chat, user, []))()
    chat.refresh_from_db()
    assert chat.session_driver == ''
    assert chat.session_reference == ''

@pytest.mark.django_db
def test_structured_repair_does_not_replay_referenced_tool_result(monkeypatch, settings, release):
    release(models=[model_row('m', efforts=['low'], default_effort='low')])
    user = get_user_model().objects.create_user(username='repair-with-reference')
    chat = AssistantChat.objects.create(owner=user, scope='s', selected_driver='openai_api', selected_model='m', selected_effort='low')
    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda u, s: True
    checks, requests = [], []
    def check(c, u, refs):
        checks.append(list(refs))
        return [True for _ in refs]
    settings.DCM_ASSISTANT_TOOL_RESULT_VALIDITY = check
    class Responses:
        async def create(self, **kwargs):
            requests.append(copy.deepcopy(kwargs))
            n = len(requests)
            async def events():
                output = []
                if n == 1:
                    item = NS(type='function_call', id='item', call_id='call', name='lookup', arguments='{}')
                    yield NS(type='response.output_item.added', item=item)
                    output = [item]
                else:
                    yield NS(type='response.output_text.delta', delta='draft' if n == 2 else 'valid')
                yield NS(type='response.completed', response=NS(usage=NS(input_tokens=2, output_tokens=1), output=output))
            return events()
    monkeypatch.setattr(turns, 'build_system_prompt', lambda chat: 'system')
    tool = ToolSpec('lookup', 'Lookup', '', {'type': 'object'}, lambda *_: ToolResult('earlier synthetic result', [], 'repair-ref'))
    monkeypatch.setattr(turns, 'tools_for_chat', lambda chat: [tool])
    monkeypatch.setattr(turns, '_make_driver', lambda *args: openai_api.OpenAIDriver(NS(responses=Responses())))
    attempts = []
    def after(*args):
        attempts.append(args[-1])
        return AfterTurnResult(repair='Return valid JSON') if len(attempts) == 1 else None
    monkeypatch.setattr(turns, 'process_after_turn', after)
    async def emit(_):
        pass
    async_to_sync(turns.run_turn)(chat, user, 'q', emit)
    assert len(requests) == 3
    assert 'earlier synthetic result' in json.dumps(requests[1])
    assert 'earlier synthetic result' not in json.dumps(requests[2])
    assert checks == [['repair-ref']]
