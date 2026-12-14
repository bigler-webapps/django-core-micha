import pytest
from types import SimpleNamespace

from django_core_micha.assistant import group_chat_completion as routing
from django_core_micha.assistant.models import AssistantChat, AssistantTurn

pytestmark = pytest.mark.django_db


def test_group_completion_requires_same_route_and_revision(monkeypatch, django_user_model):
    monkeypatch.setattr(routing, 'policy_enabled', lambda: True)
    user = django_user_model.objects.create_user(username='synthetic-group')
    chat = AssistantChat.objects.create(owner=user, scope='project', selected_entry_id='chat-id',
        selected_policy_revision=7, selected_source_id='private', selected_driver='anthropic_api',
        selected_model='chat-model', selected_provider='claude', selected_family='sonnet', selected_effort='low')
    turn = AssistantTurn.objects.create(chat=chat, sequence=1, user_text='question', state='completed',
        selection_id='chat-id', policy_revision=7, source_id='private', driver='anthropic_api',
        model='chat-model', provider='claude', family='sonnet', effort='low')
    bound = {'group': 'operator', 'source_id': 'private', 'driver': 'anthropic_api',
        'model': 'chat-model', 'provider': 'claude', 'family': 'sonnet',
        'masking_mode': 'standard', 'masking_contract': 'modes'}
    row = {**bound, 'model': 'completion-model', 'entry_id': 'completion-id', 'policy_revision': 7,
           'efforts': ['low'], 'is_default': True}
    candidates = [row]
    monkeypatch.setattr(routing, 'verify_group_selection', lambda *a, **k: bound)
    monkeypatch.setattr(routing, 'group_entries', lambda *a, **k: candidates)
    monkeypatch.setattr(routing, '_usable', lambda *a: True)
    monkeypatch.setattr(routing, 'entries', lambda: [])
    assert routing.completion_route(chat, turn, user)['entry'] == 'completion-id'
    candidates[:] = [{**row, 'source_id': 'ordinary'}]
    assert routing.completion_route(chat, turn, user) is None
    candidates[:] = [{**row, 'policy_revision': 8}]
    assert routing.completion_route(chat, turn, user) is None
    candidates.clear()
    assert routing.completion_route(chat, turn, user) is None
    chat.selected_policy_revision = 8
    chat.save(update_fields=['selected_policy_revision'])
    assert routing.completion_route(chat, turn, user) is None


@pytest.mark.parametrize('change', ['none', 'absent', 'revoked', 'revision', 'dispatch'])
@pytest.mark.parametrize('route_mode', ['paid', 'subscription', 'missing_context'])
def test_group_summary_and_title_use_only_current_completion(monkeypatch, settings, django_user_model, change, route_mode):
    from asgiref.sync import async_to_sync
    from django_core_micha.ai_policy import group_selection
    from django_core_micha.assistant import completion, group_chat_selection, title, turns
    from django_core_micha.billing import services

    user = django_user_model.objects.create_user(username='group-summary-title')
    fallback = 'A shortened fallback title'
    chat = AssistantChat.objects.create(owner=user, scope='project', title=fallback,
        selected_entry_id='chat-id', selected_policy_revision=7, selected_source_id='private',
        selected_driver='anthropic_api', selected_model='chat-model', selected_provider='claude',
        selected_family='sonnet', selected_effort='low')
    turn = AssistantTurn.objects.create(chat=chat, sequence=1, user_text='question', assistant_text='answer',
        state='completed', context_tokens=100, selection_id='chat-id', policy_revision=7,
        source_id='private', driver='anthropic_api', model='chat-model', provider='claude',
        family='sonnet', effort='low')
    AssistantTurn.objects.create(chat=chat, sequence=2, state='completed', user_text='later',
        assistant_text='later answer', context_tokens=100)
    settings.DCM_AI_POLICY_ENABLED = True
    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda *_: True
    settings.DCM_ASSISTANT_LIMITS = {'context_limit_tokens': 1, 'summary_keep_turns': 1}
    settings.DCM_ASSISTANT_MASKING_CONTRACT = 'legacy'
    settings.DCM_AI_POLICY_SOURCES = {'private': {'driver': 'anthropic_api',
        'credential_setting': 'SYNTHETIC_GROUP_KEY', 'billing_source': 'paid'}}
    settings.SYNTHETIC_GROUP_KEY = 'synthetic-key'
    if route_mode != 'paid':
        chat.selected_driver = turn.driver = 'claude_cli'
        chat.save(update_fields=['selected_driver'])
        turn.save(update_fields=['driver'])
        settings.DCM_ASSISTANT_MASKING_CONTRACT = 'modes'
        settings.DCM_AI_POLICY_SOURCES['private'] = {'driver': 'claude_cli'}
        from django_core_micha.assistant.disclosure import ProtectedPayload
        if route_mode == 'subscription':
            settings.DCM_ASSISTANT_PROTECTED_DERIVED_TEXT = lambda chat, user, turn, purpose, prompt: ProtectedPayload(
                'test-source', 'release', 'v1', prompt)
        class Session:
            def mode(self): return 'context'
            async def prepare(self, value): return value.value
            async def recheck(self): pass
        class Guard:
            async def recheck(self): pass
        async def open_guard(*args): return Guard()
        monkeypatch.setattr('django_core_micha.assistant.disclosure.open_session', lambda *a, **k: Session())
        monkeypatch.setattr('django_core_micha.assistant.subscription_route.open_guard', open_guard)
    bound = {'group': 'operator', 'source_id': 'private', 'driver': chat.selected_driver,
        'model': 'chat-model', 'provider': 'claude', 'family': 'sonnet',
        'masking_mode': 'standard' if route_mode == 'paid' else 'context',
        'masking_contract': 'legacy' if route_mode == 'paid' else 'modes'}
    row = {**bound, 'model': 'completion-model', 'entry_id': 'completion-id',
        'policy_revision': 7, 'efforts': ['low'], 'is_default': True, 'capabilities': ['completion']}
    ordinary = {**row, 'entry_id': 'ordinary-id', 'source_id': 'ordinary'}
    state = {'grant': change != 'absent', 'revision': 7}
    def verify(*args, **kwargs):
        if not state['grant'] or state['revision'] != 7:
            raise ValueError('invalid_selection')
        return bound
    def resolve(*args, **kwargs):
        if not state['grant'] or state['revision'] != 7 or kwargs['entry'] != 'completion-id':
            raise ValueError('invalid_selection')
        return dict(row)
    monkeypatch.setattr(routing, 'verify_group_selection', verify)
    monkeypatch.setattr(routing, 'group_entries', lambda *a, **k: [row, ordinary])
    monkeypatch.setattr(routing, '_usable', lambda *a: True)
    monkeypatch.setattr(group_chat_selection, '_usable', lambda *a: True)
    monkeypatch.setattr(group_chat_selection, 'active', lambda: True)
    monkeypatch.setattr(group_selection, 'resolve_group_selection', resolve)
    monkeypatch.setattr(title, 'over_limit', lambda *_: False)
    calls, bills = [], []
    class Driver:
        async def stream(self, **kwargs):
            if route_mode != 'paid':
                assert kwargs['disclosure'].mode() == 'context'
                assert await kwargs['authorize']()
            calls.append((kwargs['source_id'], kwargs['model'], kwargs['credential'],
                          kwargs['effort'], kwargs['billing_purpose']))
            yield {'type': 'delta', 'text': 'Generated title' if kwargs['billing_purpose'] == 'title' else 'Generated summary'}
            yield {'type': 'usage', 'usage': {'input_tokens': 1, 'output_tokens': 1, 'reported': True}}
    monkeypatch.setattr(completion, '_make_driver', lambda *_: Driver())
    monkeypatch.setattr(services, 'require_ai_usage_adapter', lambda *a: None)
    monkeypatch.setattr(services, 'record_ai_call', lambda **kwargs: bills.append(kwargs))
    if change in ('revoked', 'revision'):
        assert routing.completion_route(chat, turn, user)['entry'] == 'completion-id'
        if change == 'revoked':
            state['grant'] = False
        else:
            state['revision'] = 8
    if change == 'dispatch':
        from asgiref.sync import sync_to_async
        original = completion.acomplete
        async def revoke_after_selection(*args, **kwargs):
            await sync_to_async(AssistantChat.objects.filter(pk=chat.pk).update)(selected_entry_id='changed')
            return await original(*args, **kwargs)
        monkeypatch.setattr(completion, 'acomplete', revoke_after_selection)
        monkeypatch.setattr(title, 'acomplete', revoke_after_selection)
    summary = async_to_sync(turns._summarize_if_needed)(chat, user, 'next', turn)
    if change == 'dispatch':
        AssistantChat.objects.filter(pk=chat.pk).update(selected_entry_id='chat-id')
    generated = async_to_sync(title.generate_title)(turn, user, fallback)
    chat.refresh_from_db()
    if change == 'none' and route_mode != 'missing_context':
        assert summary and summary.text == 'Generated summary'
        assert generated and chat.title == 'Generated title'
        credential = 'synthetic-key' if route_mode == 'paid' else ''
        assert calls == [('private', 'completion-model', credential, 'low', 'summary'),
                         ('private', 'completion-model', credential, 'low', 'title')]
        expected_bills = [('private', 'completion-model', 'summary'), ('private', 'completion-model', 'title')] if route_mode == 'paid' else []
        assert [(bill['source_id'], bill['model'], bill['purpose']) for bill in bills] == expected_bills
    else:
        assert summary is None and generated is None
        assert chat.title == fallback and calls == [] and bills == []
