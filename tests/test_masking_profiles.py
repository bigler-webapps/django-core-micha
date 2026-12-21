import pytest
from django.test import override_settings
from django_core_micha.ai_policy.masking import get_masking_profile

pytestmark = pytest.mark.django_db

BASELINE = {"birth_date": False, "iban": False, "bank_account_number": False, "card_number": False}


@pytest.mark.parametrize("settings_override", [
    {},
    {"DCM_AI_POLICY_ENABLED": True, "DCM_AI_POLICY_APP_ID": "app", "DCM_AI_POLICY_ENVIRONMENT": "test"},
])
def test_builtin_profiles_do_not_depend_on_a_configured_policy(settings_override):
    with override_settings(**settings_override):
        baseline, context = get_masking_profile("baseline"), get_masking_profile("context")
        assert (baseline.id, baseline.revision, baseline.version, baseline.requires_detector) == ("baseline", 1, 1, False)
        assert baseline.types == BASELINE
        assert (context.id, context.revision, context.version, context.requires_detector) == ("context", 1, 1, True)
        assert context.types == {**BASELINE, "person_name": True, "address": False, "phone": False, "email": False}
        for other in ("standard", "", None, "Context"):
            assert get_masking_profile(other) is None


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
