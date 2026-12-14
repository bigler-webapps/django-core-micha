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


def test_group_only_uses_current_persisted_authority(managed_settings, monkeypatch):
    from datetime import timedelta
    from django.contrib.auth import get_user_model
    from django.utils import timezone
    from django_core_micha.ai_policy.group_selection import group_entries, resolve_group_selection
    from django_core_micha.billing.effective import store_billing_snapshot

    user = get_user_model().objects.create_user(username="group-only")
    monkeypatch.setattr("django_core_micha.ai_policy.group_selection.source_available", lambda row: True)
    data = access_policy(1)
    data["access"]["privileged"]["masking"]["acct-a"]["mode"] = "standard"
    def store(scope, key, payload, revision=1, revoked=False, app="bigler-consult"):
        return store_billing_snapshot(app=app, scope_type=scope, scope_key=key,
            revision=revision, revoked=revoked, payload=payload)
    def entries():
        return group_entries(user, project="project", refresh=False)
    with managed_settings, override_settings(DCM_BILLING_APP="bigler-consult",
            DCM_BILLING_PLAN_FEATURES=None, DCM_AI_POLICY_GROUP_ONLY=True,
            DCM_ASSISTANT_SCOPE_PERMISSION=lambda user, scope: True):
        apply_policy(data)
        store("group", "user", {})
        assert entries() == []
        store("account", str(user.pk), {"group": "user"}, app="other-app")
        assert entries() == []
        store("account", str(user.pk), {"group": "user"})
        initial = entries()
        assert initial and {row["group"] for row in initial} == {"user"}
        key = initial[0]["entry_id"]
        store("account", str(user.pk), {"group": "privileged"}, revision=2)
        # A missing privileged rule must not be mistaken for an expired grant.
        assert entries() == []
        store("group", "privileged", {"plan": "free"})
        assert {row["group"] for row in entries()} == {"privileged"}
        with pytest.raises(ValueError, match="invalid_selection"):
            resolve_group_selection(user, project="project", entry=key, revision=1, refresh=False)
        store("account", str(user.pk), {}, revision=3, revoked=True)
        assert {row["group"] for row in entries()} == {"user"}
        store("account", str(user.pk), {"group": "privileged",
            "expires_at": (timezone.now() - timedelta(seconds=1)).isoformat()}, revision=4)
        assert {row["group"] for row in entries()} == {"user"}
        store("group", "user", {}, revision=2, revoked=True)
        assert entries() == []


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("provider,family,driver", [("openai", "sol", "openai_api"),
                                                  ("claude", "sonnet", "anthropic_api")])
def test_shared_extraction_default_requires_all_explicit_standards(managed_settings, monkeypatch, version, provider, family, driver):
    from copy import deepcopy
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.find_spec", lambda name: object())
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.refresh_policy", lambda: None)
    with managed_settings, override_settings(DCM_AI_POLICY_SHARED_EXTRACTION_DEFAULT=True,
            DCM_AI_POLICY_SOURCES={"acct-a": {"driver": driver, "credential_setting": "ACCOUNT_A_KEY"}}):
        row = {"provider": provider, "family": family, "source_id": "acct-a", "model_id": "same",
               "capabilities": ["chat", "extraction"], "efforts": ["low"]}
        group = {"allowed": {"acct-a": ["same"]}, "standard": {"source_id": "acct-a", "model_id": "same"},
                 "masking": {"acct-a": {"mode": "standard", "route": driver}}, "claude_subscription": False,
                 "families": [row], "verified_execution": []}
        data = {**policy(), "allowed": {"acct-a": ["same"]}, "families": [row],
                "default_family": {"provider": provider, "family": family},
                "access": {"contract_version": version, **{name: deepcopy(group) for name in ("user", "privileged", "operator")}}}
        apply_policy(data)
        selected = resolve_workload(None, rows=(), workload="extraction", effort="low", refresh=False)
        assert (selected.source_id, selected.driver, selected.model) == ("acct-a", driver, "same")
        assert resolve_workload(None, rows=(), workload="extraction", source="acct-a", model="same", effort="low", refresh=False).model == "same"
        for kwargs in ({"source": "acct-b", "model": "same"}, {"effort": "high"},
                       {"entry": "wrong"}, {"driver": "wrong", "model": "same"},
                       {"model": "wrong", "source": "acct-a"},
                       {"provider": "wrong", "family": family}, {"provider": provider, "family": "wrong"}):
            with pytest.raises(ValueError):
                resolve_workload(None, rows=(), workload="extraction", refresh=False, **kwargs)
        for workload in ("chat", "completion"):
            with pytest.raises(ValueError):
                resolve_workload(None, rows=(), workload=workload, refresh=False)
        with override_settings(DCM_AI_POLICY_SHARED_EXTRACTION_DEFAULT="true"):
            with pytest.raises(ValueError):
                resolve_workload(None, rows=(), workload="extraction", refresh=False)
        with override_settings(ACCOUNT_A_KEY=""):
            with pytest.raises(ValueError):
                resolve_workload(None, rows=(), workload="extraction", refresh=False)

        from django_core_micha.extraction import ExtractionRequest
        from django_core_micha.extraction import service
        from django_core_micha.extraction.errors import DocumentExtractionError
        calls = []
        module = service.openai_driver if driver == "openai_api" else service.anthropic_driver
        monkeypatch.setattr(module, "extract", lambda *args, **kwargs: calls.append(True) or object())
        monkeypatch.setattr(service, "reserve_for_extraction", lambda **kwargs: None)
        monkeypatch.setattr(service, "charge_user_for_response", lambda **kwargs: None)
        request = ExtractionRequest(system_prompt="", user_prompt="", schema={}, max_output_tokens=1,
                                    effort="low", thinking={})
        kwargs = {"provider": "openai" if driver == "openai_api" else "anthropic", "api_key": "a-secret",
                  "model": "same", "source_id": "acct-a", "user_id": None, "managed_selection": selected}
        service.extract_document(request, **kwargs)
        assert calls == [True]
        from dataclasses import replace
        for changes in ({"source_id": "acct-b"}, {"model": "other"}, {"driver": "other"},
                        {"effort": "high"}, {"credential": "stale"}, {"family": "other"},
                        {"provider": "other"}, {"revision": 0}, {"row": {}}):
            with pytest.raises(DocumentExtractionError):
                service.extract_document(request, **{**kwargs, "managed_selection": replace(selected, **changes)})
        for changes in ({"source_id": "acct-b"}, {"model": "other"}, {"api_key": "stale"},
                        {"provider": "anthropic" if driver == "openai_api" else "openai"}):
            with pytest.raises(DocumentExtractionError):
                service.extract_document(request, **{**kwargs, **changes, "managed_selection": None})
        assert calls == [True]

        from django.apps import apps
        installed = apps.is_installed
        monkeypatch.setattr(apps, "is_installed", lambda name: False if name in (
            "django_core_micha.assistant", "django_core_micha.billing") else installed(name))
        assert resolve_workload(None, workload="extraction", effort="low", refresh=False).model == "same"

        reservation = object()
        released = []
        def reserve(**unused):
            AIModelPolicy.objects.update(revision=2)
            return reservation
        monkeypatch.setattr(service, "reserve_for_extraction", reserve)
        monkeypatch.setattr(service, "release_reservation", lambda **kw: released.append(kw["reservation"]))
        with pytest.raises(DocumentExtractionError):
            service.extract_document(request, **kwargs)
        assert released == [reservation] and calls == [True]
        monkeypatch.setattr(service, "reserve_for_extraction", lambda **unused: None)
        AIModelPolicy.objects.update(revision=2)
        with pytest.raises(DocumentExtractionError):
            service.extract_document(request, **kwargs)
        assert calls == [True]


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("case", ["different_model", "different_source", "family", "capability",
                                  "permission", "unavailable", "credential", "cli", "malformed", "unsupported", "off"])
def test_access_direct_service_refuses_unsafe_defaults(managed_settings, monkeypatch, version, case):
    from copy import deepcopy
    from django_core_micha.extraction import ExtractionRequest, service
    from django_core_micha.extraction.errors import DocumentExtractionError
    row = {"provider": "openai", "family": "sol", "source_id": "acct-a", "model_id": "same",
           "capabilities": ["chat", "extraction"], "efforts": ["low"]}
    group = {"allowed": {"acct-a": ["same"]}, "standard": {"source_id": "acct-a", "model_id": "same"},
             "masking": {"acct-a": {"mode": "standard", "route": "openai_api"}},
             "claude_subscription": False, "families": [row], "verified_execution": []}
    data = {**policy(), "allowed": {"acct-a": ["same"]}, "families": [row],
            "default_family": {"provider": "openai", "family": "sol"},
            "access": {"contract_version": version, **{name: deepcopy(group) for name in ("user", "privileged", "operator")}}}
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.refresh_policy", lambda: None)
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.find_spec", lambda name: object())
    calls = []
    monkeypatch.setattr(service.openai_driver, "extract", lambda *a, **kw: calls.append(True))
    request = ExtractionRequest(system_prompt="", user_prompt="", schema={}, max_output_tokens=1, effort="low", thinking={})
    sources = {"acct-a": {"driver": "openai_api", "credential_setting": "ACCOUNT_A_KEY"},
               "acct-b": {"driver": "openai_api", "credential_setting": "ACCOUNT_B_KEY"}}
    with managed_settings, override_settings(DCM_AI_POLICY_SHARED_EXTRACTION_DEFAULT=True, DCM_AI_POLICY_SOURCES=sources):
        if case in ("different_model", "different_source"):
            source = "acct-b" if case == "different_source" else "acct-a"
            model = "same" if case == "different_source" else "other"
            other = {**row, "source_id": source, "model_id": model, "family": "astra"}
            data["allowed"].setdefault(source, []).append(model)
            for name in ("user", "privileged", "operator"):
                item = data["access"][name]
                item["allowed"].setdefault(source, []).append(model)
                item["masking"][source] = {"mode": "standard", "route": "openai_api"}
                item["families"].append(other)
            data["families"].append(other)
            data["access"]["user"]["standard"] = {"source_id": source, "model_id": model}
        elif case == "family":
            data["access"]["user"]["families"][0]["family"] = "astra"
        elif case == "capability":
            data["access"]["user"]["families"][0]["capabilities"] = ["chat"]
        apply_policy(data)
        if case in ("malformed", "unsupported", "permission"):
            access = deepcopy(AIModelPolicy.objects.get().access)
            if case == "malformed": access["user"] = {}
            elif case == "unsupported": access["contract_version"] = 99
            else: access["user"]["allowed"] = {"acct-b": ["same"]}
            AIModelPolicy.objects.update(access=access)
        if case == "unavailable": monkeypatch.setattr("django_core_micha.ai_policy.resolver.find_spec", lambda name: None)
        overrides = {}
        if case == "credential": overrides["ACCOUNT_A_KEY"] = ""
        if case == "off": overrides["DCM_AI_POLICY_SHARED_EXTRACTION_DEFAULT"] = False
        if case == "cli": overrides["DCM_AI_POLICY_SOURCES"] = {"acct-a": {"driver": "claude_cli", "credential_setting": "ACCOUNT_A_KEY"}}
        with override_settings(**overrides), pytest.raises(DocumentExtractionError):
            service.extract_document(request, provider="openai", api_key="a-secret", model="same", source_id="acct-a", user_id=None)
        assert calls == []


@pytest.mark.parametrize("change", ["revision", "access", "disappears", "legacy"])
def test_resolver_refuses_state_change_during_candidate_construction(managed_settings, monkeypatch, change):
    from copy import deepcopy
    from django_core_micha.ai_policy import resolver
    row = {"provider": "openai", "family": "sol", "source_id": "acct-a", "model_id": "same",
           "capabilities": ["chat", "extraction"], "efforts": ["low"]}
    group = {"allowed": {"acct-a": ["same"]}, "standard": {"source_id": "acct-a", "model_id": "same"},
             "masking": {"acct-a": {"mode": "standard", "route": "openai_api"}},
             "claude_subscription": False, "families": [row], "verified_execution": []}
    data = {**policy(), "allowed": {"acct-a": ["same"]}, "families": [row],
            "default_family": {"provider": "openai", "family": "sol"},
            "access": {"contract_version": 1, **{name: deepcopy(group) for name in ("user", "privileged", "operator")}}}
    with managed_settings, override_settings(DCM_AI_POLICY_SHARED_EXTRACTION_DEFAULT=True,
            DCM_AI_POLICY_SOURCES={"acct-a": {"driver": "openai_api", "credential_setting": "ACCOUNT_A_KEY"}}):
        apply_policy(data)
        old = AIModelPolicy.objects.get()
        new = deepcopy(old)
        if change == "revision": new.revision += 1
        elif change == "access": new.access["user"]["masking"]["acct-a"]["mode"] = "context"
        elif change == "legacy": new.access = None
        else: new = None
        states = iter((old, new))
        monkeypatch.setattr(resolver, "current_policy", lambda: next(states))
        monkeypatch.setattr(resolver, "find_spec", lambda name: object())
        with pytest.raises(ValueError):
            resolve_workload(None, rows=(), workload="extraction", refresh=False)


def test_missing_policy_refuses_managed_source(managed_settings, monkeypatch):
    from django_core_micha.extraction import ExtractionRequest, service
    from django_core_micha.extraction.errors import DocumentExtractionError
    calls = []
    monkeypatch.setattr(service.openai_driver, "extract", lambda *a, **kw: calls.append(True))
    request = ExtractionRequest(system_prompt="", user_prompt="", schema={}, max_output_tokens=1, effort="low", thinking={})
    with managed_settings:
        for source in ("acct-a", "", "unknown"):
            with pytest.raises(DocumentExtractionError):
                service.extract_document(request, provider="openai", api_key="a-secret", model="same", source_id=source, user_id=None)
    assert calls == []


@pytest.mark.parametrize("initial,final", [("legacy", "access"), ("disabled", "access"),
                                         ("legacy", "missing"), ("disabled", "missing")])
def test_policy_transition_during_admission_releases_reservation(managed_settings, monkeypatch, initial, final):
    from types import SimpleNamespace
    from django_core_micha.ai_policy import policy as policy_module
    from django_core_micha.extraction import ExtractionRequest, service
    from django_core_micha.extraction.errors import DocumentExtractionError
    current = [initial]
    states = {"legacy": SimpleNamespace(access=None), "access": SimpleNamespace(access={}), "missing": None}
    monkeypatch.setattr(policy_module, "policy_enabled", lambda: current[0] != "disabled")
    monkeypatch.setattr(policy_module, "current_policy", lambda: states[current[0]])
    reservation, calls, released = object(), [], []
    def reserve(**kwargs):
        current[0] = final
        return reservation
    monkeypatch.setattr(service, "reserve_for_extraction", reserve)
    monkeypatch.setattr(service, "release_reservation", lambda **kwargs: released.append(kwargs["reservation"]))
    monkeypatch.setattr(service.openai_driver, "extract", lambda *args, **kwargs: calls.append(True))
    request = ExtractionRequest(system_prompt="", user_prompt="", schema={}, max_output_tokens=1, effort="low", thinking={})
    with managed_settings, pytest.raises(DocumentExtractionError):
        service.extract_document(request, provider="openai", api_key="key", model="same", user_id=None)
    assert calls == [] and released == [reservation]


@pytest.mark.parametrize("disjoint", [False, True])
def test_shared_extraction_intersects_group_efforts(managed_settings, monkeypatch, disjoint):
    from copy import deepcopy
    row = {"provider": "openai", "family": "sol", "source_id": "acct-a", "model_id": "same",
           "capabilities": ["chat", "extraction"], "efforts": ["low", "medium", "high"]}
    group = {"allowed": {"acct-a": ["same"]}, "standard": {"source_id": "acct-a", "model_id": "same"},
             "masking": {"acct-a": {"mode": "standard", "route": "openai_api"}},
             "claude_subscription": False, "families": [row], "verified_execution": []}
    groups = {name: deepcopy(group) for name in ("user", "privileged", "operator")}
    groups["user"]["families"][0]["efforts"] = ["low", "medium"]
    groups["privileged"]["families"][0]["efforts"] = ["high"] if disjoint else ["medium", "high"]
    data = {**policy(), "allowed": {"acct-a": ["same"]}, "families": [row],
            "default_family": {"provider": "openai", "family": "sol"},
            "access": {"contract_version": 1, **groups}}
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.find_spec", lambda name: object())
    with managed_settings, override_settings(DCM_AI_POLICY_SHARED_EXTRACTION_DEFAULT=True):
        apply_policy(data)
        with pytest.raises(ValueError):
            resolve_workload(None, rows=(), workload="extraction", effort="low", refresh=False)
        if disjoint:
            with pytest.raises(ValueError):
                resolve_workload(None, rows=(), workload="extraction", effort="medium", refresh=False)
        else:
            assert resolve_workload(None, rows=(), workload="extraction", effort="medium", refresh=False).effort == "medium"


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
