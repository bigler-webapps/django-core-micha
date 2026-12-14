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


def test_completion_binding_revalidates_exact_workload_and_route(monkeypatch, settings):
    from types import SimpleNamespace
    from django_core_micha.assistant import completion
    from django_core_micha.ai_policy import group_selection, resolver

    row = {"source_id": "synthetic", "driver": "anthropic_api", "model": "model",
           "provider": "anthropic", "family": "sonnet", "efforts": ["low"]}
    calls = []

    def verify(user, **kwargs):
        calls.append(kwargs)
        return row

    monkeypatch.setattr(group_selection, "resolve_group_selection", verify)
    monkeypatch.setattr("django_core_micha.assistant.group_chat_selection._usable", lambda user, candidate: True)
    monkeypatch.setattr(resolver, "source_config", lambda source: {"driver": "anthropic_api", "credential_setting": "TEST_COMPLETION_KEY"})
    monkeypatch.setattr(resolver, "credential_setting", lambda config: "TEST_COMPLETION_KEY")
    settings.TEST_COMPLETION_KEY = "synthetic"
    user = SimpleNamespace(pk=1)
    selected = completion._managed_completion(user, "project", "opaque", 7, "low")
    assert calls[0]["workload"] == "completion"
    assert (calls[0]["project"], calls[0]["entry"], calls[0]["revision"]) == ("project", "opaque", 7)
    completion._managed_completion(user, "project", "opaque", 7, "low", selected)
    with pytest.raises(ValueError, match="invalid_selection"):
        completion._managed_completion(user, "project", "opaque", 8, "low", selected)


@pytest.mark.parametrize("purpose", ["completion", "extraction"])
def test_completion_rechecks_binding_before_repair(monkeypatch, purpose):
    from types import SimpleNamespace
    from django.apps import apps
    from django_core_micha.assistant import completion, group_chat_selection, masking_contract

    selected = SimpleNamespace(driver="anthropic_api", model="synthetic", effort="low",
                               source_id="synthetic", credential="synthetic")
    checks, calls = [], []

    def binding(user, project, entry, revision, effort, expected=None, workload="completion"):
        checks.append((project, entry, revision, workload))
        if len(checks) == 3:
            raise ValueError("invalid_selection")
        return selected

    class Provider:
        async def stream(self, **kwargs):
            calls.append(kwargs)
            yield {"type": "delta", "text": "not json"}

    monkeypatch.setattr(completion, "policy_enabled", lambda: True)
    monkeypatch.setattr(group_chat_selection, "active", lambda: True)
    monkeypatch.setattr(completion, "_managed_completion", binding)
    monkeypatch.setattr(completion, "_make_driver", lambda *args: Provider())
    monkeypatch.setattr(masking_contract, "masking_contract", lambda: "legacy")
    original = apps.is_installed
    monkeypatch.setattr(apps, "is_installed", lambda name: False if name == "django_core_micha.billing" else original(name))
    with pytest.raises(completion.DriverError):
        completion.complete(SimpleNamespace(pk=1), prompt="synthetic", project="project",
                            entry="opaque", policy_revision=7, effort="low", purpose=purpose,
                            response_schema={"type": "object", "properties": {"ok": {"type": "boolean"}},
                                             "required": ["ok"], "additionalProperties": False})
    assert checks == [("project", "opaque", 7, purpose)] * 3
    assert len(calls) == 1


def test_real_completion_and_extraction_choices_are_workload_bound(monkeypatch, settings):
    from types import SimpleNamespace
    from django.contrib.auth import get_user_model
    from django_core_micha.ai_policy import group_selection
    from django_core_micha.assistant import completion
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking

    user = get_user_model().objects.create_user(username="completion-workloads")
    family = {"provider": "claude", "family": "sonnet", "source_id": "api", "model_id": "model",
              "capabilities": ["chat", "completion", "extraction"], "efforts": ["low"]}
    access = {"families": [family], "allowed": {"api": ["model"]},
              "standard": {"source_id": "api", "model_id": "model"},
              "masking": {"api": {"route": "anthropic_api", "mode": "standard"}}}
    state = SimpleNamespace(pk=1, revision=7, app_id="app", environment="test", access={"user": access})
    settings.DCM_AI_POLICY_ENABLED = True
    settings.DCM_AI_POLICY_APP_ID = settings.DCM_BILLING_APP = "app"
    settings.DCM_AI_POLICY_ENVIRONMENT = "test"
    settings.DCM_AI_POLICY_SOURCES = {"api": {"driver": "anthropic_api", "credential_setting": "SYNTHETIC_KEY"}}
    settings.SYNTHETIC_KEY = "synthetic"
    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda *_: True
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "app", "test", {
        workload: WorkloadMasking(ready=True) for workload in ("chat", "completion")})
    monkeypatch.setattr(group_selection, "current_policy", lambda: state)
    monkeypatch.setattr(group_selection, "refresh_policy", lambda: None)
    monkeypatch.setattr("django_core_micha.billing.effective.resolve_effective_billing", lambda **_: SimpleNamespace(group="user"))
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.source_available", lambda row: True)
    monkeypatch.setattr(group_selection, "source_available", lambda row: True)
    monkeypatch.setattr(completion, "entries", lambda: [])
    monkeypatch.setattr(completion, "entry_usable", lambda *args: True)
    def issue(workload):
        return group_selection.group_entries(user, project="project", workload=workload, rows=[])[0]["entry_id"]
    chat, complete, extraction = (issue(workload) for workload in ("chat", "completion", "extraction"))
    assert len({chat, complete, extraction}) == 3
    assert completion._managed_completion(user, "project", complete, 7, "low").model == "model"
    assert completion._managed_completion(user, "project", extraction, 7, "low", workload="extraction").model == "model"
    for key, workload in ((chat, "completion"), (complete, "extraction"), (extraction, "completion")):
        with pytest.raises(ValueError, match="invalid_selection"):
            completion._managed_completion(user, "project", key, 7, "low", workload=workload)
    family["capabilities"] = ["extraction"]
    assert completion._managed_completion(user, "project", extraction, 7, "low", workload="extraction").model == "model"
    with pytest.raises(ValueError, match="invalid_selection"):
        completion._managed_completion(user, "project", complete, 7, "low")
