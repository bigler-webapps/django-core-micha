import copy
import pytest
from django.test import override_settings
from django_core_micha.ai_policy.masking import apply_masking, get_masking_profile
from django_core_micha.ai_policy.policy import PolicyError, refresh_policy

pytestmark = pytest.mark.django_db


def publication(revision=1):
    def rule():
        return {"action": "mask", "restorable": False}
    return {"schema": 1, "revision": revision, "environment": "test", "profiles": {
        "baseline": {"id": "baseline", "version": 1, "includes": [], "detectors": ["deterministic"],
                     "types": {k: rule() for k in ("birth_date", "iban", "bank_account_number", "card_number")}, "name_restoration": "none"},
        "context": {"id": "context", "version": 2, "includes": ["baseline"], "detectors": ["deterministic", "local_context"],
                    "types": {k: rule() for k in ("person_name", "address", "phone", "email")}, "name_restoration": "none"}}}


@override_settings(DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID="app", DCM_AI_POLICY_ENVIRONMENT="test")
def test_independent_revision_identity_and_conflicts():
    assert apply_masking(publication(2))
    same = publication(2)
    same["profiles"]["context"]["detectors"].reverse()
    assert not apply_masking(same)
    assert not apply_masking(publication(1))
    bad = copy.deepcopy(same)
    bad["profiles"]["context"]["version"] = 3
    with pytest.raises(PolicyError):
        apply_masking(bad)
    assert get_masking_profile("context").revision == 2
    assert "iban" in get_masking_profile("context").types
    with override_settings(DCM_AI_POLICY_APP_ID="other"):
        assert get_masking_profile("baseline") is None


@override_settings(DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID="app", DCM_AI_POLICY_ENVIRONMENT="test")
def test_ack_after_application_and_legacy_fallback(django_capture_on_commit_callbacks):
    model = {"app_id": "app", "environment": "test", "revision": 4,
             "allowed": {"source": ["model"]}, "standard": {"source_id": "source", "model_id": "model"}}
    class Transport:
        payload = {**model, "masking": publication(7)}
        calls = []
        def get(self): return self.payload
        def applied(self, revision, masking_revision=None):
            assert get_masking_profile("baseline").revision == 7
            self.calls.append((revision, masking_revision))
    transport = Transport()
    with django_capture_on_commit_callbacks(execute=True):
        refresh_policy(transport=transport, force=True)
    assert transport.calls == [(4, 7)]
    transport.payload = {**model, "masking": {"schema": 1}}
    with django_capture_on_commit_callbacks(execute=True):
        refresh_policy(transport=transport, force=True)
    assert transport.calls[-1] == (4, None)
    assert get_masking_profile("baseline").revision == 7
    class Legacy:
        def get(self): return {**model, "masking": publication(7)}
        def applied(self, revision): self.revision = revision
    legacy = Legacy()
    with django_capture_on_commit_callbacks(execute=True):
        refresh_policy(transport=legacy, force=True)
    assert legacy.revision == 4


@pytest.mark.django_db(transaction=True)
@override_settings(DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID="rollback-app", DCM_AI_POLICY_ENVIRONMENT="test")
def test_rollback_never_acknowledges():
    from django.db import transaction
    class Transport:
        calls = []
        def get(self):
            return {"app_id": "rollback-app", "environment": "test", "revision": 4,
                    "allowed": {"source": ["model"]}, "standard": {"source_id": "source", "model_id": "model"},
                    "masking": publication(7)}
        def applied(self, *args, **kwargs): self.calls.append((args, kwargs))
    transport = Transport()
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            refresh_policy(transport=transport, force=True)
            raise RuntimeError("rollback")
    assert transport.calls == []
    assert get_masking_profile("baseline") is None


def test_workload_capability_and_digest(settings):
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking, masking_capability_report, resolve_workload_mode
    from django_core_micha.assistant.protected_input import selection_digest
    from django_core_micha.assistant.masking_detector import MaskingError
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_AI_POLICY_APP_ID = "app"
    settings.DCM_AI_POLICY_ENVIRONMENT = "test"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "app", "test", {"chat": WorkloadMasking(True, "context", True)})
    assert resolve_workload_mode("chat", "openai_api") == "context"
    assert masking_capability_report("chat", "openai_api")["ready"] is True
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    assert masking_capability_report("chat", "openai_api")["reason"] == "capability_missing"
    with pytest.raises(MaskingError):
        resolve_workload_mode("chat", "openai_api")
    exclusions = {"category": (), "message": False, "context": ()}
    standard = selection_digest("modes", "c", None, {}, mode="standard", exclusions=exclusions)
    assert standard != selection_digest("modes", "c", None, {}, mode="context", exclusions=exclusions)
    assert standard != selection_digest("modes", "c", None, {}, mode="standard", exclusions={**exclusions, "message": True})
    assert selection_digest("legacy", "c", None, {}) == selection_digest("legacy", "c", None, {}, mode="context", exclusions=exclusions)


def test_capability_reports_and_refusals(settings, monkeypatch):
    from django_core_micha.assistant.masking_modes import MaskingCapability as Cap, WorkloadMasking as Entry, masking_capability_report as report, resolve_workload_mode as resolve
    from django_core_micha.assistant.masking_detector import MaskingError
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_AI_POLICY_APP_ID, settings.DCM_AI_POLICY_ENVIRONMENT = "private-app", "private-env"
    def cap(entries, schema=1, app="private-app", env="private-env"):
        return Cap(schema, app, env, entries)
    for workload, route in [("chat", "openai_api"), ("chat", "anthropic_api"), ("completion", "openai_api"), ("completion", "anthropic_api"), ("mcp", "mcp")]:
        for mode in (["standard"] if workload == "completion" else ["standard", "context"]):
            settings.DCM_ASSISTANT_MASKING_CAPABILITY = cap({workload: Entry(True, mode, True)})
            assert resolve(workload, route) == mode
            assert report(workload, route) == {"schema": 1, "contract": "modes", "workload": workload, "route": route, "mode": mode, "ready": True, "reason": None}
    valid = cap({"chat": Entry(True, "context", True)})
    cases = [(None, "chat", "openai_api", "capability_missing"), (object(), "chat", "openai_api", "capability_invalid"),
             (cap({}, schema=2), "chat", "openai_api", "capability_invalid"), (cap({}, app="other"), "chat", "openai_api", "target_mismatch"),
             (cap({}, env="other"), "chat", "openai_api", "target_mismatch"), (valid, "unknown", "openai_api", "workload_unknown"),
             (cap({}), "chat", "openai_api", "workload_undeclared"), (valid, "chat", "claude_cli", "route_unsupported"),
             (cap({"chat": object()}), "chat", "openai_api", "capability_invalid"), (cap({"chat": Entry(1)}), "chat", "openai_api", "not_ready"),
             (cap({"chat": Entry(True, "bad")}), "chat", "openai_api", "mode_unsupported"),
             (cap({"chat": Entry(True, "context", 1)}), "chat", "openai_api", "exclusions_unreviewed"),
             (cap({"completion": Entry(True, "context", True)}), "completion", "openai_api", "mode_unsupported")]
    for capability, workload, route, reason in cases:
        settings.DCM_ASSISTANT_MASKING_CAPABILITY = capability
        result = report(workload, route)
        assert result["reason"] == reason and result["ready"] is False and result["mode"] is None
        assert "private-app" not in str(result) and "private-env" not in str(result)
        with pytest.raises(MaskingError, match="masking_capability_unavailable"):
            resolve(workload, route)
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = valid
    for name in ("DCM_AI_POLICY_APP_ID", "DCM_AI_POLICY_ENVIRONMENT"):
        original = getattr(settings, name)
        setattr(settings, name, "")
        assert report("chat", "openai_api")["reason"] == "target_mismatch"
        setattr(settings, name, original)
    current = [valid]
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = lambda: current[0]
    assert resolve("chat", "openai_api") == "context"
    current[0] = None
    assert report("chat", "openai_api")["reason"] == "capability_invalid"
    import django_core_micha.assistant.masking_modes as modes
    monkeypatch.setattr(modes, "import_string", lambda path: lambda: current[0])
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = "private.path"
    current[0] = valid
    assert resolve("chat", "openai_api") == "context"
    current[0] = None
    assert report("chat", "openai_api")["reason"] == "capability_invalid"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    settings.DCM_ASSISTANT_MASKING_DETECTOR_ENABLED = True
    assert report("chat", "openai_api")["reason"] == "capability_missing"
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "legacy"
    assert report("chat", "openai_api")["reason"] == "contract_not_modes"


def test_selection_digest_compatibility_and_exclusions(monkeypatch):
    import hashlib, json
    from django_core_micha.assistant.protected_input import selection_digest
    import django_core_micha.assistant.masking_modes as modes
    rules = {("field",): "free_text"}
    for contract in ("legacy", "field_selection"):
        old = {"contract": contract, "category": "cat", "message_kind": None, "rules": [[["field"], "free_text"]]}
        expected = hashlib.sha256(json.dumps(old, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        assert selection_digest(contract, "cat", None, rules) == expected
    exclusions = {"category": (), "message": False, "context": ()}
    def digest(mode="standard", exclusions=exclusions):
        return selection_digest("modes", "cat", None, rules, mode=mode, exclusions=exclusions)
    original = digest()
    assert original != digest("context")
    for key, value in [("category", (("a",),)), ("context", (("b",),)), ("message", True)]:
        assert original != digest(exclusions={**exclusions, key: value})
    monkeypatch.setattr(modes, "CAPABILITY_SCHEMA", 2)
    assert original != digest()
