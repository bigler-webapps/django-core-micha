import copy

import pytest
from django.db import transaction

from django_core_micha.ai_policy.masking import apply_masking
from django_core_micha.ai_policy.models import AIModelPolicy, AIMaskingPolicy
from django_core_micha.ai_policy.policy import (
    PolicyError, acknowledge_revision, apply_policy, refresh_policy, validate_policy,
)
from tests.test_ai_policy import managed_settings, operator_policy, policy
from tests.test_operator_policy_regressions import Transport, masking

pytestmark = pytest.mark.django_db


def test_stale_legacy_response_does_not_apply_masking(managed_settings, django_capture_on_commit_callbacks):
    with managed_settings:
        apply_policy(policy(2))
        apply_masking(masking(1))
        transport = Transport({**policy(1), "masking": masking(2)})
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=transport, force=True)
        assert AIModelPolicy.objects.get().revision == 2
        assert AIMaskingPolicy.objects.get().revision == 1
        assert transport.calls == []


@pytest.mark.parametrize("first,second,expected", [(None, 1, 1), (1, 2, 2), (1, None, None)])
def test_same_policy_revision_accepts_independent_masking_changes(
        managed_settings, django_capture_on_commit_callbacks, first, second, expected):
    def payload(revision):
        return {**operator_policy(5), **({"masking": masking(revision)} if revision else {})}

    old, new = Transport(payload(first)), Transport(payload(second))
    with managed_settings:
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=old, force=True)
            refresh_policy(transport=new, force=True)
        assert old.calls == []
        kwargs = {"operator_contract_version": 1}
        if expected is not None:
            kwargs["masking_revision"] = expected
        assert new.calls == [(5, kwargs)]
        retry = Transport()
        with django_capture_on_commit_callbacks(execute=True):
            acknowledge_revision(5, transport=retry)
        assert retry.calls == [(5, kwargs)]
        if first is not None and second is None:
            assert AIMaskingPolicy.objects.get().revision == first


def test_same_policy_masking_conflict_and_rollback_preserve_binding(
        managed_settings, django_capture_on_commit_callbacks):
    initial = Transport({**operator_policy(5), "masking": masking(1)})
    with managed_settings:
        refresh_policy(transport=initial, force=True)
        conflict = copy.deepcopy(masking(1))
        conflict["profiles"]["baseline"]["version"] += 1
        with pytest.raises(PolicyError, match="conflicting_revision"):
            refresh_policy(transport=Transport({**operator_policy(5), "masking": conflict}), force=True)
        pending = Transport({**operator_policy(5), "masking": masking(2)})
        with pytest.raises(RuntimeError), transaction.atomic():
            refresh_policy(transport=pending, force=True)
            acknowledge_revision(5, transport=pending)
            raise RuntimeError("rollback")
        assert AIMaskingPolicy.objects.get().revision == 1
        retry = Transport()
        with django_capture_on_commit_callbacks(execute=True):
            acknowledge_revision(5, transport=retry)
        assert retry.calls == [(5, {"operator_contract_version": 1, "masking_revision": 1})]
        assert pending.calls == []


def test_signed_revision_boundary(managed_settings, django_capture_on_commit_callbacks):
    maximum = (1 << 63) - 1
    with managed_settings:
        transport = Transport({**operator_policy(maximum), "masking": masking(maximum)})
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=transport, force=True)
        assert transport.calls == [(maximum, {"operator_contract_version": 1, "masking_revision": maximum})]
        with pytest.raises(PolicyError):
            validate_policy(operator_policy(maximum + 1))
        with pytest.raises(PolicyError):
            apply_masking(masking(maximum + 1))


def test_representative_old_consumer_uses_legacy_response(managed_settings):
    class OldConsumer:
        def refresh(self, transport):
            response = transport.get()
            # The legacy reader consumes its known fields and ignores extensions.
            self.revision = response["revision"]
            self.allowed = response["allowed"]
            self.standard = response["standard"]
            self.masking = response["masking"]
            transport.applied(response["revision"], masking_revision=response["masking"]["revision"])

    transport = Transport({**policy(4), "masking": masking(3)})
    with managed_settings:
        consumer = OldConsumer()
        consumer.refresh(transport)
        assert consumer.revision == 4
        assert consumer.allowed == policy(4)["allowed"]
        assert consumer.standard == policy(4)["standard"]
        assert consumer.masking == masking(3)
        assert transport.calls == [(4, {"masking_revision": 3})]
