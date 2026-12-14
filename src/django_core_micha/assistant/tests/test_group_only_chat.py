import json

import pytest
from asgiref.sync import async_to_sync

from django_core_micha.assistant import turns
from django_core_micha.assistant.disclosure import ProtectedInputSpec
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import AfterTurnResult
from django_core_micha.assistant.tests.test_chat_field_selection import PRIVATE, selected
from django_core_micha.assistant.tests.test_chat_selection_boundaries import group_chat, _choice, _public_choices
from django_core_micha.assistant.tests.test_protected_input import chat_setup, emit, protected_setup
from django_core_micha.billing.effective import store_billing_snapshot

pytestmark = pytest.mark.django_db


@pytest.fixture
def group_only(group_chat, settings, monkeypatch):
    f = group_chat
    settings.DCM_AI_POLICY_GROUP_ONLY = True
    settings.DCM_BILLING_PLAN_FEATURES = {}
    monkeypatch.setattr('django_core_micha.billing.effective.resolve_effective_billing', lambda **_: None)
    store_billing_snapshot(app='synthetic', scope_type='group', scope_key='user', revision=1, revoked=False, payload={})
    store_billing_snapshot(app='synthetic', scope_type='account', scope_key=str(f.user.pk),
                           revision=1, revoked=False, payload={'group': 'user'})
    return f


def revise(f, *, revoked=False):
    store_billing_snapshot(app='synthetic', scope_type='account', scope_key=str(f.user.pk),
                           revision=2, revoked=revoked, payload={} if revoked else {'group': 'user'})


def test_group_only_chat_masks_and_hides_authority(group_only, settings):
    f = group_only
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec('test-source', 'release', 'v1', 'birth_date')
    choices = _public_choices(f)
    assert len(choices) == 1
    assert not {'source_id', 'model', 'driver', 'group', '_group_authority'} & set(choices[0])
    async_to_sync(turns.run_turn)(f.chat, f.user, PRIVATE, emit, selection=_choice(choices[0]))
    assert len(f.client.requests) == 1
    assert PRIVATE not in json.dumps(f.client.requests)


@pytest.mark.parametrize('change', ['revised', 'revoked', 'consent', 'protection', 'source'])
def test_group_only_queue_changes_prevent_provider_call(group_only, settings, monkeypatch, protected_setup, change):
    f = group_only
    choice = _choice(_public_choices(f)[0])
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec('test-source', 'release', 'v1', 'birth_date')
    def change_before_dispatch(*args, **kwargs):
        if change in ('revised', 'revoked'):
            revise(f, revoked=change == 'revoked')
        elif change == 'consent':
            protected_setup['release_allowed'] = False
        elif change == 'protection':
            settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
        else:
            f.state.access['user']['allowed'] = {}
        return None
    monkeypatch.setattr(turns, 'build_turn_context', change_before_dispatch)
    with pytest.raises(DriverError):
        async_to_sync(turns.run_turn)(f.chat, f.user, PRIVATE, emit, selection=choice)
    assert f.client.requests == []


def test_group_only_revision_requires_fresh_choice(group_only):
    f = group_only
    old = _choice(_public_choices(f)[0])
    revise(f)
    fresh = _choice(_public_choices(f)[0])
    assert old['entry'] != fresh['entry']
    with pytest.raises(DriverError, match='invalid_selection'):
        async_to_sync(turns.run_turn)(f.chat, f.user, 'synthetic', emit, selection=old)
    async_to_sync(turns.run_turn)(f.chat, f.user, 'synthetic', emit, selection=fresh)
    assert len(f.client.requests) == 1


def test_group_only_rechecks_grant_before_repair(group_only, monkeypatch):
    f = group_only
    choice = _choice(_public_choices(f)[0])
    def revoke(*_):
        revise(f, revoked=True)
        return AfterTurnResult(repair='retry')
    monkeypatch.setattr(turns, 'process_after_turn', revoke)
    with pytest.raises(DriverError):
        async_to_sync(turns.run_turn)(f.chat, f.user, 'synthetic', emit, selection=choice)
    assert len(f.client.requests) == 1


@pytest.mark.parametrize('change', ['grant', 'session'])
def test_group_only_rechecks_revision_and_session_before_repair(group_only, monkeypatch, change):
    f = group_only
    choice = _choice(_public_choices(f)[0])
    from unittest.mock import AsyncMock
    authorize = AsyncMock(return_value=True)
    def revoke_and_repair(*_):
        if change == 'grant':
            revise(f)
        else:
            authorize.return_value = False
        return AfterTurnResult(repair='retry')
    monkeypatch.setattr(turns, 'process_after_turn', revoke_and_repair)
    with pytest.raises(DriverError):
        async_to_sync(turns.run_turn)(f.chat, f.user, 'synthetic', emit, selection=choice, authorize=authorize)
    assert len(f.client.requests) == 1


def test_group_only_without_policy_rejects_legacy_enqueue(group_only, settings):
    settings.DCM_AI_POLICY_ENABLED = False
    with pytest.raises(DriverError, match='invalid_selection'):
        async_to_sync(turns.run_turn)(group_only.chat, group_only.user, 'synthetic', emit)
    assert group_only.client.requests == []
