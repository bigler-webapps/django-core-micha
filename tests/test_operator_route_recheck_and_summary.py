import pytest
from asgiref.sync import async_to_sync
from django.test import override_settings

from tests.test_operator_route_dispatch import configured, _chat, _prepare, _user
from django_core_micha.assistant.operator_route import OperatorRouteGrant
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import AfterTurnResult
from django_core_micha.assistant.models import AssistantTurn

pytestmark = pytest.mark.django_db


async def emit(_frame):
    pass


@pytest.mark.parametrize('route', ['operator', 'ordinary', 'revoked', 'stale'])
def test_summary_uses_authorized_source(configured, monkeypatch, route):
    from django_core_micha.assistant import completion, turns
    user = _user()
    chat = _chat(user)
    grant = {'value': None if route == 'ordinary' else OperatorRouteGrant('1')}
    calls = []
    class Driver:
        async def stream(self, **kwargs):
            calls.append((kwargs['source_id'], kwargs['model'], kwargs['credential'], kwargs['billing_purpose']))
            yield {'type': 'delta', 'text': 'summary'}
            yield {'type': 'usage', 'usage': {'input_tokens': 1, 'output_tokens': 1, 'reported': True}}
    monkeypatch.setattr(completion, '_make_driver', lambda *_: Driver())
    with override_settings(DCM_ASSISTANT_OPERATOR_ROUTE=lambda *_: grant['value'],
                           DCM_ASSISTANT_LIMITS={'context_limit_tokens': 1, 'summary_keep_turns': 1}):
        turn = turns._start(chat.pk, user.pk, 'current')
        chat.refresh_from_db()
        AssistantTurn.objects.filter(pk=turn.pk).update(state='completed', context_tokens=100)
        AssistantTurn.objects.create(chat=chat, sequence=turn.sequence + 1, state='completed',
                                     user_text='old', assistant_text='answer', context_tokens=100)
        if route == 'revoked': grant['value'] = None
        if route == 'stale': grant['value'] = OperatorRouteGrant('stale')
        result = async_to_sync(turns._summarize_if_needed)(chat, user, 'next', turn)
    if route in ('revoked', 'stale'):
        assert result is None and calls == []
    else:
        expected = ('ordinary', 'paid-model', 'ordinary-secret', 'summary') if route == 'ordinary' else ('operator', 'operator-model', 'operator-secret', 'summary')
        assert result.text == 'summary' and calls == [expected]


def test_route_change_before_initial_dispatch(configured, monkeypatch):
    from django_core_micha.assistant import turns
    user = _user(); chat = _chat(user); calls = []
    _prepare(monkeypatch, calls)
    grant = {'value': OperatorRouteGrant('1')}
    with override_settings(DCM_ASSISTANT_OPERATOR_ROUTE=lambda *_: grant['value']):
        queued = turns._start(chat.pk, user.pk, 'queued')
        grant['value'] = OperatorRouteGrant('stale')
        monkeypatch.setattr(turns, '_start', lambda *_: queued)
        with pytest.raises(DriverError, match='operator_route_unavailable'):
            async_to_sync(turns.run_turn)(chat, user, 'queued', emit)
    assert calls == []


def test_revocation_between_provider_rounds(configured, monkeypatch):
    user = _user(); chat = _chat(user); calls = []
    turns = _prepare(monkeypatch, calls)
    grant = {'value': OperatorRouteGrant('1')}
    class Driver:
        async def stream(self, **kwargs):
            calls.append(kwargs['source_id'])
            grant['value'] = None
            yield {'type': 'delta', 'text': 'draft'}
    monkeypatch.setattr(turns, '_make_driver', lambda *_: Driver())
    monkeypatch.setattr(turns, 'process_after_turn', lambda *_: AfterTurnResult(repair='retry'))
    with override_settings(DCM_ASSISTANT_OPERATOR_ROUTE=lambda *_: grant['value']):
        with pytest.raises(DriverError, match='operator_route_unavailable'):
            async_to_sync(turns.run_turn)(chat, user, 'hello', emit)
    assert calls == ['operator']


def test_grant_changes_across_turns_and_effort(configured, monkeypatch):
    user = _user(); chat = _chat(user); calls = []
    turns = _prepare(monkeypatch, calls)
    grant = {'value': None}
    with override_settings(DCM_ASSISTANT_OPERATOR_ROUTE=lambda *_: grant['value']):
        first = async_to_sync(turns.run_turn)(chat, user, 'first', emit)
        grant['value'] = OperatorRouteGrant('1', required=False)
        second = async_to_sync(turns.run_turn)(chat, user, 'second', emit)
        grant['value'] = None
        third = async_to_sync(turns.run_turn)(chat, user, 'third', emit)
    assert (first.source_id, second.source_id, third.source_id) == ('ordinary', 'operator', 'ordinary')
    assert second.effort == 'medium' and calls[1] == ('operator-model', 'operator')


def test_required_queued_turn_rejects_later_opt_out(configured, monkeypatch):
    user = _user(); chat = _chat(user); calls = []
    turns = _prepare(monkeypatch, calls)
    grant = {'value': OperatorRouteGrant('1')}
    with override_settings(DCM_ASSISTANT_OPERATOR_ROUTE=lambda *_: grant['value']):
        queued = turns._start(chat.pk, user.pk, 'queued')
        grant['value'] = None
        monkeypatch.setattr(turns, '_start', lambda *_: queued)
        with pytest.raises(DriverError, match='operator_route_unavailable'):
            async_to_sync(turns.run_turn)(chat, user, 'queued', emit)
    assert calls == []



@pytest.mark.parametrize("change", ["credential", "model", "driver"])
def test_route_rechecked_between_rounds(configured, monkeypatch, change):
    from dataclasses import replace
    from django.conf import settings
    user = _user(); chat = _chat(user); calls = []
    turns = _prepare(monkeypatch, calls)
    original = turns._recheck_managed_turn
    class Driver:
        async def stream(self, **kwargs):
            calls.append(kwargs['credential'])
            if len(calls) == 1:
                settings.OPERATOR_KEY = 'new-secret'
            yield {'type': 'delta', 'text': 'draft'}
    def recheck(turn, user):
        resolved = original(turn, user)
        if calls and change in ('model', 'driver'):
            return replace(resolved, **{change: 'changed'})
        return resolved
    monkeypatch.setattr(turns, '_make_driver', lambda *_: Driver())
    monkeypatch.setattr(turns, '_recheck_managed_turn', recheck)
    monkeypatch.setattr(turns, 'process_after_turn', lambda *_: AfterTurnResult(repair='retry') if len(calls) == 1 else AfterTurnResult())
    with override_settings(DCM_ASSISTANT_OPERATOR_ROUTE=lambda *_: OperatorRouteGrant('1')):
        if change == 'credential':
            async_to_sync(turns.run_turn)(chat, user, 'hello', emit)
            assert calls == ['operator-secret', 'new-secret']
        else:
            with pytest.raises(DriverError, match='operator_route_unavailable'):
                async_to_sync(turns.run_turn)(chat, user, 'hello', emit)
            assert calls == ['operator-secret']
