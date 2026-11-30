import copy

import pytest
from django.db import transaction

from django_core_micha.ai_policy.masking import apply_masking
from django_core_micha.ai_policy.models import AIModelPolicy, AIMaskingPolicy
from django_core_micha.ai_policy.policy import (
    PolicyError, acknowledge_revision, apply_policy, operator_chat_route, policy_dict,
    refresh_policy, validate_policy,
)
from tests.test_ai_policy import managed_settings, operator_policy, policy
from tests.test_masking_profiles import publication

pytestmark = pytest.mark.django_db


class Transport:
    def __init__(self, payload=None):
        self.payload = payload
        self.calls = []

    def get(self):
        return self.payload

    def applied(self, revision, **kwargs):
        self.calls.append((revision, kwargs))


def masking(revision=1):
    return {**publication(revision), "environment": "staging"}


@pytest.mark.parametrize("failure", ["invalid", "conflict", "stale"])
def test_composite_masking_failure_rolls_back_policy(managed_settings, django_capture_on_commit_callbacks, failure):
    transport = Transport()
    with managed_settings:
        apply_policy(operator_policy(1))
        apply_masking(masking(2))
        bad = masking(2 if failure == "conflict" else 1)
        if failure == "invalid":
            bad["schema"] = 2
        elif failure == "conflict":
            bad["profiles"]["baseline"]["version"] = 3
        transport.payload = {**operator_policy(2, False), "masking": bad}
        with django_capture_on_commit_callbacks(execute=True):
            with pytest.raises(PolicyError):
                refresh_policy(transport=transport, force=True)
        assert AIModelPolicy.objects.get().revision == 1
        assert operator_chat_route()["revision"] == 1
        assert AIMaskingPolicy.objects.get().revision == 2
        assert transport.calls == []


def test_legacy_round_trip_and_explicit_route_removal(managed_settings):
    with managed_settings:
        apply_policy(policy())
        legacy = policy_dict()
        assert "operator_route" not in legacy
        assert validate_policy(legacy).operator_route is None
        assert not apply_policy(legacy)
        apply_policy(operator_policy(2))
        with pytest.raises(PolicyError, match="invalid_operator_contract"):
            apply_policy(policy(3))
        assert operator_chat_route()["revision"] == 2
        apply_policy(operator_policy(3, False))
        assert operator_chat_route() is None


def test_route_binding_capabilities_and_default_isolation(managed_settings):
    with managed_settings:
        payload = operator_policy()
        with pytest.raises(PolicyError, match="policy_target_mismatch"):
            validate_policy({**payload, "app_id": "other"}, expected_app_id="bigler-consult")
        for capabilities in (None, [], ["invalid"], ["completion"]):
            bad = copy.deepcopy(payload)
            if capabilities is None:
                del bad["families"][0]["capabilities"]
            else:
                bad["families"][0]["capabilities"] = capabilities
            with pytest.raises(PolicyError):
                validate_policy(bad)
        apply_policy(payload)
        state = AIModelPolicy.objects.get()
        assert (state.default_provider, state.default_family) == ("openai", "sol")
        apply_policy(operator_policy(2, False))
        state.refresh_from_db()
        assert (state.default_provider, state.default_family) == ("openai", "sol")


def test_legacy_server_and_stale_ack_suppression(managed_settings, django_capture_on_commit_callbacks):
    transport = Transport(policy(1))
    with managed_settings:
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=transport, force=True)
        assert transport.calls == [(1, {})]
        transport.calls.clear()
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=transport, force=True)
            apply_policy(policy(2))
        assert transport.calls == []
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=transport, force=True)
        assert transport.calls == []


def test_acknowledge_revision_commit_rollback_and_stale(managed_settings, django_capture_on_commit_callbacks):
    transport = Transport()
    with managed_settings:
        refresh_policy(transport=Transport(operator_policy(4294967299)), force=True)
        with django_capture_on_commit_callbacks(execute=True):
            acknowledge_revision(4294967299, transport=transport)
            assert transport.calls == []
        assert transport.calls == [(4294967299, {"operator_contract_version": 1})]
        transport.calls.clear()
        with pytest.raises(RuntimeError):
            with transaction.atomic():
                acknowledge_revision(4294967299, transport=transport)
                raise RuntimeError("rollback")
        with django_capture_on_commit_callbacks(execute=True):
            acknowledge_revision(4294967299, transport=transport)
            apply_policy(operator_policy(4294967300, False))
        assert transport.calls == []
        with pytest.raises(PolicyError, match="unapplied_revision"):
            acknowledge_revision(4294967299, transport=transport)
