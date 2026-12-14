import pytest
from django.test import override_settings

from django_core_micha.ai_policy.models import AIModelPolicy
from django_core_micha.ai_policy.policy import PolicyError, apply_policy, refresh_policy, validate_policy
from django_core_micha.ai_policy.resolver import resolve_workload

pytestmark = pytest.mark.django_db


def policy(revision=1, standard_source="acct-a", standard_model="same"):
    return {
        "app_id": "bigler-consult",
        "environment": "staging",
        "revision": revision,
        "allowed": {"acct-a": ["same", "other"], "acct-b": ["same"]},
        "standard": {"source_id": standard_source, "model_id": standard_model},
    }


@pytest.fixture
def managed_settings(monkeypatch):
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.find_spec", lambda package: object() if package == "openai" else None)
    return override_settings(
        DCM_AI_POLICY_ENABLED=True,
        DCM_AI_POLICY_APP_ID="bigler-consult",
        DCM_AI_POLICY_ENVIRONMENT="staging",
        DCM_AI_POLICY_SOURCES={
            "acct-a": {"driver": "openai_api", "label": "Account A", "credential_setting": "ACCOUNT_A_KEY"},
            "acct-b": {"driver": "openai_api", "label": "Account B", "credential_setting": "ACCOUNT_B_KEY"},
        },
        ACCOUNT_A_KEY="a-secret",
        ACCOUNT_B_KEY="b-secret",
    )


def test_validate_rejects_bad_revision_and_identity():
    with pytest.raises(PolicyError) as error:
        validate_policy({**policy(), "revision": True})
    assert error.value.code == "invalid_policy"
    with pytest.raises(PolicyError) as error:
        validate_policy(policy(), expected_app_id="other-app")
    assert error.value.code == "policy_target_mismatch"
    with pytest.raises(PolicyError, match="policy_target_mismatch"):
        validate_policy(policy(), expected_environment="production")


def test_apply_is_revisioned_and_same_revision_conflicts(managed_settings):
    with managed_settings:
        assert apply_policy(policy()) is True
        assert apply_policy(policy()) is False
        assert AIModelPolicy.objects.get().revision == 1
        with pytest.raises(PolicyError) as error:
            apply_policy({**policy(), "allowed": {"acct-a": ["same", "different"], "acct-b": ["same"]}})
        assert error.value.code == "conflicting_revision"
        assert apply_policy(policy(2, "acct-b")) is True
        state = AIModelPolicy.objects.get()
        assert state.revision == 2 and state.standard_source_id == "acct-b"


def test_resolver_keeps_source_identity_and_never_uses_legacy_credential(managed_settings):
    rows = [
        {"source_id": "acct-a", "driver": "openai_api", "model": "same", "efforts": ["low"]},
        {"source_id": "acct-b", "driver": "openai_api", "model": "same", "efforts": ["low"]},
    ]
    with managed_settings:
        apply_policy(policy())
        standard = resolve_workload(None, rows=rows, effort="low")
        explicit = resolve_workload(None, rows=rows, source="acct-b", model="same", effort="low")
        assert standard.source_id == "acct-a" and standard.credential == "a-secret"
        assert "a-secret" not in repr(standard)
        assert explicit.source_id == "acct-b" and explicit.credential == "b-secret"
        with override_settings(ACCOUNT_B_KEY=""):
            with pytest.raises(ValueError) as error:
                resolve_workload(None, rows=rows, source="acct-b", model="same", effort="low")
        assert str(error.value) == "invalid_selection"


def test_refresh_acknowledges_durable_revision_and_ignores_delayed_update(managed_settings):
    class Transport:
        payload = policy(2, "acct-b")
        reads = 0

        def get(self):
            self.reads += 1
            return self.payload

        def applied(self, revision):
            assert revision == AIModelPolicy.objects.get().revision == 2

    transport = Transport()
    with managed_settings:
        assert refresh_policy(transport=transport).revision == 2
        assert refresh_policy(transport=transport).revision == 2
        assert transport.reads == 1
        transport.payload = policy(1)
        assert refresh_policy(transport=transport, force=True).revision == 2


def test_managed_resolver_keeps_last_applied_policy_during_outage(monkeypatch, managed_settings):
    def outage():
        raise RuntimeError("offline")

    monkeypatch.setattr("django_core_micha.ai_policy.resolver.refresh_policy", outage)
    rows = [{"source_id": "acct-a", "driver": "openai_api", "model": "same", "efforts": ["low"]}]
    with managed_settings:
        with pytest.raises(ValueError, match="unavailable"):
            resolve_workload(None, rows=rows)
        apply_policy(policy())
        assert resolve_workload(None, rows=rows).source_id == "acct-a"


def operator_policy(revision=1, route=True):
    result = policy(revision)
    result["families"] = [{"provider": "openai", "family": "sol", "source_id": "acct-a",
                           "model_id": "same", "capabilities": ["chat"]}]
    result["default_family"] = {"provider": "openai", "family": "sol"}
    result["operator_route"] = {"contract_version": 1, "route": (
        {"source_id": "acct-a", "provider": "openai", "family": "sol"} if route else None)}
    return result


def test_operator_route_round_trip_and_validation(managed_settings):
    from django_core_micha.ai_policy.policy import operator_chat_route, policy_dict
    with managed_settings:
        apply_policy(policy())
        assert operator_chat_route() is None
        composite = 4294967299
        assert apply_policy(operator_policy(composite))
        assert operator_chat_route() == {"source_id": "acct-a", "provider": "openai", "family": "sol",
                                         "revision": composite, "contract_version": 1}
        assert policy_dict()["standard"] == policy()["standard"]
        assert not apply_policy(operator_policy(composite))
        with pytest.raises(PolicyError, match="conflicting_revision"):
            apply_policy(operator_policy(composite, False))
        assert not apply_policy(operator_policy(2, False))
        bad = operator_policy(composite + 1)
        bad["operator_route"]["route"]["source_id"] = "acct-b"
        with pytest.raises(PolicyError, match="invalid_operator_route"):
            apply_policy(bad)
        bad["operator_route"]["contract_version"] = 3
        with pytest.raises(PolicyError, match="invalid_operator_contract"):
            apply_policy(bad)
        with pytest.raises(PolicyError, match="policy_target_mismatch"):
            apply_policy({**operator_policy(composite + 1), "environment": "production"})
        assert apply_policy(operator_policy(composite + 1, False))
        assert operator_chat_route() is None


def test_versioned_ack_after_commit_exact_revision_and_rollback(managed_settings, django_capture_on_commit_callbacks):
    from django.db import transaction
    class Transport:
        payload = operator_policy(4294967299)
        calls = []
        def get(self):
            return self.payload
        def applied(self, revision, **kwargs):
            self.calls.append((revision, kwargs))
    transport = Transport()
    with managed_settings:
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=transport, force=True)
            assert transport.calls == []
        assert transport.calls == [(4294967299, {"operator_contract_version": 1})]
        transport.calls.clear()
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=transport, force=True)
            apply_policy(operator_policy(4294967300, False))
        assert transport.calls == []
        transport.payload = operator_policy(4294967301)
        with pytest.raises(RuntimeError):
            with transaction.atomic():
                refresh_policy(transport=transport, force=True)
                raise RuntimeError("rollback")
        assert AIModelPolicy.objects.get().revision == 4294967300
        assert transport.calls == []


def test_versioned_ack_has_no_legacy_fallback(managed_settings, django_capture_on_commit_callbacks, caplog):
    class OldTransport:
        calls = []
        def get(self):
            return operator_policy()
        def applied(self, revision, **kwargs):
            self.calls.append((revision, kwargs))
            raise TypeError("unsupported contract")
    transport = OldTransport()
    with managed_settings, django_capture_on_commit_callbacks(execute=True):
        refresh_policy(transport=transport, force=True)
    assert transport.calls == [(1, {"operator_contract_version": 1})]
    assert "secret" not in caplog.text and "acct-a" not in caplog.text


def access_policy(revision):
    from copy import deepcopy
    value = policy(revision)
    value["allowed"] = {"acct-a": ["same"]}
    group = {
        "allowed": {"acct-a": ["same"]},
        "standard": {"source_id": "acct-a", "model_id": "same"},
        "masking": {"acct-a": {"mode": "standard", "route": "openai_api"}},
        "claude_subscription": False,
        "families": [{"provider": "openai", "family": "sol", "source_id": "acct-a",
                      "model_id": "same", "capabilities": ["chat"], "efforts": ["low"]}],
        "verified_execution": [],
    }
    privileged = deepcopy(group)
    privileged["allowed"]["acct-a"].append("other")
    privileged["families"].append({"provider": "openai", "family": "astra", "source_id": "acct-a",
                                   "model_id": "other", "capabilities": ["chat"], "efforts": ["high"]})
    privileged["masking"]["acct-a"]["mode"] = "context"
    privileged["masking"]["subscription"] = {"mode": "standard", "route": "claude_subscription"}
    value["access"] = {"contract_version": 1, "user": group,
                       "privileged": privileged, "operator": deepcopy(privileged)}
    return value


def test_access_restore_replay_and_acknowledgement(managed_settings, django_capture_on_commit_callbacks):
    from copy import deepcopy
    from django_core_micha.ai_policy.policy import policy_dict

    class Transport:
        payload = access_policy(15000006)
        def __init__(self):
            self.calls = []
        def get(self):
            return self.payload
        def applied(self, revision, **kwargs):
            self.calls.append(revision)

    transport = Transport()
    with managed_settings:
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=transport, force=True)
        assert transport.calls == [15000006]
        assert policy_dict()["access"]["privileged"]["families"][1]["model_id"] == "other"
        assert not apply_policy(access_policy(15000006))
        changed = deepcopy(access_policy(15000006))
        changed["access"]["user"]["masking"]["acct-a"]["mode"] = "context"
        with pytest.raises(PolicyError, match="conflicting_revision"):
            apply_policy(changed)
        for old in (15000005, 1):
            transport.payload = access_policy(old)
            with django_capture_on_commit_callbacks(execute=True):
                refresh_policy(transport=transport, force=True)
            assert AIModelPolicy.objects.get().revision == 15000006
        assert transport.calls == [15000006]
        with pytest.raises(PolicyError, match="invalid_access_contract"):
            apply_policy(policy(15000007))
        transport.payload = access_policy(15000007)
        with django_capture_on_commit_callbacks(execute=True):
            refresh_policy(transport=transport, force=True)
        assert transport.calls == [15000006, 15000007]
        assert AIModelPolicy.objects.get().access["privileged"]["allowed"]["acct-a"] == ["same", "other"]


@pytest.mark.parametrize("mutation", ["version", "group", "mode", "route", "subscription", "intersection", "metadata"])
def test_access_rejects_invalid_delivery(managed_settings, mutation):
    value = access_policy(1)
    group = value["access"]["user"]
    if mutation == "version":
        value["access"]["contract_version"] = True
    elif mutation == "group":
        del value["access"]["operator"]
    elif mutation == "mode":
        group["masking"]["acct-a"]["mode"] = "unknown"
    elif mutation == "route":
        group["masking"]["acct-a"]["route"] = "anthropic_api"
    elif mutation == "subscription":
        group["claude_subscription"] = True
    elif mutation == "intersection":
        value["allowed"]["acct-a"].append("other")
    else:
        group["families"] = []
    with managed_settings, pytest.raises(PolicyError):
        validate_policy(value)
