import copy

import pytest

from django_core_micha.ai_policy.masking import apply_masking
from django_core_micha.ai_policy.models import AIModelPolicy, AIMaskingPolicy
from django_core_micha.ai_policy.policy import PolicyError, acknowledge_revision, apply_policy, refresh_policy
from tests.test_ai_policy import managed_settings, operator_policy, policy
from tests.test_operator_policy_regressions import Transport, masking

pytestmark = pytest.mark.django_db


def test_disabled_route_allows_newer_legacy_policy(managed_settings):
    with managed_settings:
        apply_policy(operator_policy(1))
        with pytest.raises(PolicyError, match="invalid_operator_contract"):
            apply_policy(policy(2))
        apply_policy(operator_policy(2, False))
        assert apply_policy(policy(3))
        assert AIModelPolicy.objects.get().operator_route is None


def test_old_consumer_acknowledges_legacy_composite(managed_settings, django_capture_on_commit_callbacks):
    class OldConsumerTransport:
        def __init__(self):
            self.calls = []

        def get(self):
            return {**policy(1), "masking": masking(7)}

        def applied(self, revision):
            self.calls.append(revision)

    transport = OldConsumerTransport()
    with managed_settings, django_capture_on_commit_callbacks(execute=True):
        refresh_policy(transport=transport, force=True)
    assert transport.calls == [1]
    assert AIMaskingPolicy.objects.get().revision == 7


def test_combined_persistence_and_retry_acknowledges_exact_masking(managed_settings, django_capture_on_commit_callbacks):
    transport = Transport({**operator_policy(5), "masking": masking(11)})
    with managed_settings:
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=transport, force=True)
        assert AIModelPolicy.objects.get().revision == 5
        assert AIMaskingPolicy.objects.get().revision == 11
        expected = (5, {"operator_contract_version": 1, "masking_revision": 11})
        assert transport.calls == [expected]
        transport.calls.clear()
        with django_capture_on_commit_callbacks(execute=True):
            acknowledge_revision(5, transport=transport)
        assert transport.calls == [expected]
        apply_masking(masking(12))
        with pytest.raises(PolicyError, match="unproven_revision"):
            acknowledge_revision(5, transport=transport)


def test_unbound_versioned_policy_cannot_be_acknowledged(managed_settings):
    with managed_settings:
        apply_policy(operator_policy(5))
        with pytest.raises(PolicyError, match="unproven_revision"):
            acknowledge_revision(5, transport=Transport())


@pytest.mark.parametrize("changed", ["route", "masking"])
@pytest.mark.parametrize("retry", [False, True])
def test_versioned_callback_suppressed_when_same_revision_state_changes(
        managed_settings, django_capture_on_commit_callbacks, changed, retry):
    transport = Transport({**operator_policy(5), "masking": masking(11)})
    with managed_settings:
        if retry:
            refresh_policy(transport=Transport(transport.payload), force=True)
        with django_capture_on_commit_callbacks(execute=True):
            if retry:
                acknowledge_revision(5, transport=transport)
            else:
                refresh_policy(transport=transport, force=True)
            if changed == "route":
                route = copy.deepcopy(AIModelPolicy.objects.get().operator_route)
                route["route"] = None
                AIModelPolicy.objects.update(operator_route=route)
            else:
                profiles = copy.deepcopy(AIMaskingPolicy.objects.get().profiles)
                profiles["baseline"]["version"] += 1
                AIMaskingPolicy.objects.update(profiles=profiles)
        assert transport.calls == []


def test_failed_composite_cannot_be_acknowledged_as_partial(managed_settings):
    with managed_settings:
        bad = masking(11)
        bad["schema"] = 2
        with pytest.raises(PolicyError):
            refresh_policy(transport=Transport({**operator_policy(5), "masking": bad}), force=True)
        assert not AIModelPolicy.objects.exists()
        apply_policy(operator_policy(5))
        with pytest.raises(PolicyError, match="unproven_revision"):
            acknowledge_revision(5, transport=Transport())
