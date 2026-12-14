import copy
from io import BytesIO

import pytest
from django.db import transaction
from django.test import override_settings

from django_core_micha.ai_policy.policy import (
    PolicyError, apply_policy, operator_chat_route, policy_dict, refresh_policy, validate_policy,
)
from django_core_micha.ai_policy.transport import EnrollmentTransport
from tests.test_ai_policy import access_policy, managed_settings, operator_policy, policy
from tests.test_operator_policy_regressions import Transport

pytestmark = pytest.mark.django_db


def v2(revision=1, route=True):
    payload = operator_policy(revision)
    payload["operator_route"] = {"contract_version": 2, "route": (
        {"source_id": "acct-b", "model_id": "same", "provider": "openai", "family": "sol"}
        if route else None)}
    return payload


def test_round_trip_separate_source_and_ordinary_default(managed_settings):
    with managed_settings:
        payload = v2(5)
        assert apply_policy(payload)
        assert policy_dict()["operator_route"] == payload["operator_route"]
        assert operator_chat_route() == {**payload["operator_route"]["route"], "revision": 5, "contract_version": 2}
        assert policy_dict()["standard"] == payload["standard"]
        assert policy_dict()["families"][0]["source_id"] == "acct-a"
        assert policy_dict()["default_family"] == payload["default_family"]
        assert not apply_policy(payload)
        assert apply_policy(v2(6, False))
        assert operator_chat_route() is None


@pytest.mark.parametrize("field,value", [
    ("source_id", "missing"), ("model_id", "missing"), ("provider", "claude"),
    ("family", "unknown"), ("source_id", ""), ("model_id", ""),
])
def test_invalid_route_fields(managed_settings, field, value):
    with managed_settings:
        payload = v2()
        payload["operator_route"]["route"][field] = value
        with pytest.raises(PolicyError, match="invalid_operator_route"):
            validate_policy(payload)


@pytest.mark.parametrize("config", [
    {"driver": "anthropic_api"}, {"driver": "openai_api", "enabled": False},
    {"driver": "openai_api", "eligible": False}, "credential",
])
def test_invalid_source_configuration(managed_settings, config):
    with managed_settings:
        from django.conf import settings
        sources = copy.deepcopy(settings.DCM_AI_POLICY_SOURCES)
        sources["acct-b"] = config
        with override_settings(DCM_AI_POLICY_SOURCES=sources):
            with pytest.raises(PolicyError, match="invalid_operator_route"):
                validate_policy(v2())


def test_contract_version_and_v1_regression(managed_settings):
    with managed_settings:
        payload = v2()
        payload["operator_route"]["contract_version"] = 3
        with pytest.raises(PolicyError, match="invalid_operator_contract"):
            validate_policy(payload)
        original = operator_policy()
        assert validate_policy(original).operator_route == original["operator_route"]
        invalid = operator_policy()
        invalid["operator_route"]["route"]["source_id"] = "acct-b"
        with pytest.raises(PolicyError, match="invalid_operator_route"):
            validate_policy(invalid)
        apply_policy(original)
        assert operator_chat_route() == {**original["operator_route"]["route"], "revision": 1, "contract_version": 1}


def test_revision_conflict_stale_and_active_version_change(managed_settings):
    with managed_settings:
        apply_policy(v2(4))
        assert not apply_policy(v2(3))
        with pytest.raises(PolicyError, match="conflicting_revision"):
            apply_policy(v2(4, False))
        with pytest.raises(PolicyError, match="invalid_operator_contract"):
            apply_policy(policy(5))
        assert operator_chat_route()["revision"] == 4
        assert apply_policy(operator_policy(5))
        assert operator_chat_route()["contract_version"] == 1
        apply_policy(operator_policy(6, False))
        assert operator_chat_route() is None
        assert apply_policy(operator_policy(7))


def test_ack_after_commit_and_rollback(managed_settings, django_capture_on_commit_callbacks):
    with managed_settings:
        transport = Transport(v2(7))
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=transport, force=True)
            assert transport.calls == []
        assert transport.calls == [(7, {"operator_contract_version": 2})]
        transport.calls.clear()
        with django_capture_on_commit_callbacks(execute=True):
            with pytest.raises(RuntimeError):
                with transaction.atomic():
                    transport.payload = v2(8)
                    refresh_policy(transport=transport, force=True)
                    raise RuntimeError("rollback")
        assert transport.calls == []
        assert operator_chat_route()["revision"] == 7


def test_capability_header():
    class Opener:
        def open(self, request, timeout):
            self.request = request
            return BytesIO(b"{}")

    opener = Opener()
    with override_settings(DCM_AI_POLICY_BASE_URL="https://example.test", DCM_AI_POLICY_ENROLLMENT_CREDENTIAL="test"):
        EnrollmentTransport(opener=opener).get()
    assert opener.request.get_header("X-dcm-operator-route-versions") == "1,2"


@pytest.mark.parametrize("mutation", ["missing_model", "missing_source", "extra", "non_string"])
def test_invalid_v2_route_shape(managed_settings, mutation):
    with managed_settings:
        payload = v2()
        route = payload["operator_route"]["route"]
        if mutation == "missing_model":
            del route["model_id"]
        elif mutation == "missing_source":
            del route["source_id"]
        elif mutation == "extra":
            route["extra"] = "value"
        else:
            route["model_id"] = 42
        with pytest.raises(PolicyError, match="invalid_operator_route"):
            validate_policy(payload)


def subscription_access(revision):
    payload = access_policy(revision)
    payload['access']['contract_version'] = 2
    payload['access']['operator']['claude_subscription'] = {
        'chat': {'source_id': 'cli', 'model_id': 'sonnet', 'allowed': ['sonnet', 'opus'], 'mode': 'context'},
        'completion': {'source_id': 'cli', 'model_id': 'sonnet', 'mode': 'standard'},
    }
    return payload


@pytest.mark.parametrize('chat,completion', [(True, False), (False, True), (True, True), (False, False)])
def test_access_v2_independent_workload_grants(managed_settings, chat, completion):
    from django.conf import settings
    with managed_settings:
        sources = {**settings.DCM_AI_POLICY_SOURCES, 'cli': {'driver': 'claude_cli'}}
        with override_settings(DCM_AI_POLICY_SOURCES=sources):
            payload = subscription_access(1)
            grants = payload['access']['operator']['claude_subscription']
            if not chat:
                grants['chat'] = False
            if not completion:
                grants['completion'] = False
            assert validate_policy(payload).access['operator']['claude_subscription'] == grants


@pytest.mark.parametrize('mutation', ['duplicate', 'default', 'source', 'nonoperator', 'v1'])
def test_access_v2_rejects_invalid_grants(managed_settings, mutation):
    from django.conf import settings
    with managed_settings:
        sources = {**settings.DCM_AI_POLICY_SOURCES, 'cli': {'driver': 'claude_cli'}}
        with override_settings(DCM_AI_POLICY_SOURCES=sources):
            payload = subscription_access(1)
            grant = payload['access']['operator']['claude_subscription']['chat']
            if mutation == 'duplicate':
                grant['allowed'].append('sonnet')
            elif mutation == 'default':
                grant['model_id'] = 'missing'
            elif mutation == 'source':
                grant['source_id'] = 'acct-a'
            elif mutation == 'nonoperator':
                payload['access']['user']['claude_subscription'] = copy.deepcopy(payload['access']['operator']['claude_subscription'])
            else:
                payload['access']['contract_version'] = 1
            with pytest.raises(PolicyError, match='invalid_access_contract'):
                validate_policy(payload)


def test_subscription_restore_rejects_stale_and_conflicting_replay(managed_settings, monkeypatch):
    from types import SimpleNamespace
    from asgiref.sync import async_to_sync
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django_core_micha.ai_policy import group_selection
    from django_core_micha.assistant import completion, group_chat_selection
    from django_core_micha.assistant.drivers.base import DriverError
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
    from django_core_micha.assistant.subscription_route import SubscriptionEvidence

    with managed_settings:
        sources = {**settings.DCM_AI_POLICY_SOURCES, 'cli': {'driver': 'claude_cli'}}
        local_cli = {'source_id': 'cli', 'driver': 'claude_cli', 'model': 'sonnet',
                     'subscription_family': 'sonnet', 'efforts': ['low'], 'capabilities': ['completion']}
        user = get_user_model().objects.create_user(username='restore-operator')
        capability = MaskingCapability(1, 'bigler-consult', 'staging', {
            'completion': WorkloadMasking(ready=True, routes=('claude_cli',), subscription_support=1)})
        evidence = lambda actor, workload, chat: SubscriptionEvidence(actor.pk, workload, 'current', True, actor.pk)
        with override_settings(DCM_AI_POLICY_SOURCES=sources, DCM_BILLING_APP='bigler-consult',
                DCM_ASSISTANT_SCOPE_PERMISSION=lambda *_: True, DCM_ASSISTANT_MASKING_CONTRACT='modes',
                DCM_ASSISTANT_MASKING_CAPABILITY=capability, DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE=evidence):
            monkeypatch.setattr('django_core_micha.billing.effective.resolve_effective_billing',
                                lambda **_: SimpleNamespace(group='operator'))
            monkeypatch.setattr(group_selection, 'source_available', lambda row: True)
            monkeypatch.setattr(group_selection, 'refresh_policy', lambda: None)
            monkeypatch.setattr(group_chat_selection, 'refresh_policy', lambda: None)
            monkeypatch.setattr(completion, 'entries', lambda: [local_cli])
            calls = []
            monkeypatch.setattr(completion, '_make_driver', lambda *args: calls.append(args))
            stale = subscription_access(9)
            assert apply_policy(stale)
            issued = group_selection.group_entries(user, project='project', workload='completion',
                                                   rows=[local_cli], refresh=False)
            selection = next(row['entry_id'] for row in issued if row['driver'] == 'claude_cli')
            revoked = subscription_access(10)
            revoked['access']['operator']['claude_subscription']['chat'] = False
            revoked['access']['operator']['claude_subscription']['completion'] = False
            assert apply_policy(revoked)
            assert not apply_policy(copy.deepcopy(revoked))
            # Restored BCO staging serves its old production snapshot to the same DCM consumer.
            assert not apply_policy(copy.deepcopy(stale))
            conflict = subscription_access(10)
            with pytest.raises(PolicyError, match='conflicting_revision'):
                apply_policy(conflict)
            assert policy_dict()['access']['operator']['claude_subscription']['chat'] is False
            assert policy_dict()['access']['operator']['claude_subscription']['completion'] is False
            with pytest.raises(DriverError, match='invalid_selection'):
                async_to_sync(completion.acomplete)(user, prompt='synthetic', project='project',
                                                    entry=selection, policy_revision=9, effort='low')
            assert calls == []
