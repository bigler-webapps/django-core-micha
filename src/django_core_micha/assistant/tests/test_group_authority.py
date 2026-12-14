from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from django_core_micha.ai_policy.group_authority import resolve_group_authority
from django_core_micha.ai_policy.group_selection import _selection_id
from django_core_micha.billing.effective import store_billing_snapshot
from django_core_micha.billing.models import BillingRuleSnapshot

pytestmark = pytest.mark.django_db


def store(scope, key, payload, revision=1, revoked=False):
    return store_billing_snapshot(app='app', scope_type=scope, scope_key=key,
                                  revision=revision, revoked=revoked, payload=payload)


def test_authority_rules_and_stale_binding(settings, django_user_model):
    settings.DCM_BILLING_APP = 'app'
    user = django_user_model.objects.create_user(username='authority')
    get = lambda: resolve_group_authority(app='app', user=user)
    store('group', 'user', {})
    assert get() is None
    store('account', str(user.pk), {'group': 'user'})
    first = get()
    assert first[0] == 'user'
    store('group', 'operator', {'monthly_chf': 1, 'request_chf': 1})
    assert get() == first
    state = SimpleNamespace(app_id='app', environment='test', revision=1)
    row = dict(provider='openai', family='sol', source_id='api', driver='openai_api',
               model='model', masking_mode='standard', masking_contract='modes',
               _group_authority=first[1])
    old = _selection_id(state, user, 'project', 'user', 'chat', row)
    store('account', str(user.pk), {'group': 'user'}, revision=2)
    current = get()
    store('account', str(user.pk), {'group': 'user'}, revision=2)
    for revision in (1, 2):
        with pytest.raises(ValueError, match='stale or conflicting'):
            store('account', str(user.pk), {'group': 'privileged'}, revision=revision)
    assert get() == current
    row['_group_authority'] = get()[1]
    assert _selection_id(state, user, 'project', 'user', 'chat', row) != old
    store('group', 'privileged', {'plan': 'free'})
    store('account', str(user.pk), {'group': 'privileged'}, revision=3)
    assert get()[0] == 'privileged'
    expired = (timezone.now() - timedelta(days=1)).isoformat()
    store('account', str(user.pk), {'group': 'privileged', 'expires_at': expired}, revision=4)
    assert get()[0] == 'user'
    store('account', str(user.pk), {}, revision=5, revoked=True)
    assert get()[0] == 'user'
    assert resolve_group_authority(app='other', user=user) is None
    user.is_active = False
    assert get() is None


@pytest.mark.parametrize('revoked', [False, True])
def test_privileged_rule_fallback_tracks_both_rules(settings, django_user_model, revoked):
    settings.DCM_BILLING_APP = 'app'
    user = django_user_model.objects.create_user(username='fallback')
    store('account', str(user.pk), {'group': 'privileged'})
    store('group', 'user', {})
    expired = (timezone.now() - timedelta(days=1)).isoformat()
    payload = {} if revoked else {'plan': 'free', 'expires_at': expired}
    store('group', 'privileged', payload, revoked=revoked)
    first = resolve_group_authority(app='app', user=user)
    assert first[0] == 'user'
    store('group', 'privileged', payload, revision=2, revoked=revoked)
    second = resolve_group_authority(app='app', user=user)
    assert second[0] == 'user' and second[1] != first[1]
    store('group', 'user', {}, revision=2)
    third = resolve_group_authority(app='app', user=user)
    assert third[0] == 'user' and third[1] != second[1]


def test_operator_requires_local_attestation_and_valid_limits(settings, django_user_model):
    settings.DCM_BILLING_APP = 'app'
    user = django_user_model.objects.create_user(username='operator')
    store('group', 'operator', {'plan': 'free', 'monthly_chf': 3, 'request_chf': 1})
    get = lambda: resolve_group_authority(app='app', user=user)
    assert get() is None
    settings.DCM_BILLING_OPERATOR_ATTESTATION = lambda app, actor: True
    assert get()[0] == 'operator'
    user.is_active = False
    assert get() is None
    user.is_active = True
    store('group', 'operator', {'plan': 'free', 'monthly_chf': 3}, revision=2)
    assert get() is None
    store('group', 'operator', {'plan': 'free', 'monthly_chf': 3, 'request_chf': 1}, revision=3)
    settings.DCM_BILLING_OPERATOR_ATTESTATION = lambda app, actor: False
    BillingRuleSnapshot.objects.create(app='app', scope_type='account', scope_key=str(user.pk),
                                       revision=1, revoked=False, payload={'group': 'operator'})
    assert get() is None
