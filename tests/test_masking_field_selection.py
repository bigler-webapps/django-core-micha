import asyncio
from types import SimpleNamespace

import pytest

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import disclosure
from django_core_micha.assistant.disclosure import DisclosureSession, ProtectedCategory, ProtectedPayload
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.masking import MaskingError, mask_value
from django_core_micha.assistant.masking_contract import FIELD_SELECTION, LEGACY, masking_contract
from django_core_micha.assistant.masking_selected import mask_selected

PROFILE = MaskingProfile("context", 1, 1, {"email": False, "iban": False, "person_name": True}, True)


class Detector:
    def __init__(self, failure=False, bad=False):
        self.calls = []
        self.failure = failure
        self.bad = bad

    async def detect(self, text, types):
        self.calls.append((text, types))
        if self.failure:
            raise RuntimeError("private")
        if self.bad:
            return {"schema": 1, "spans": [{"start": 0, "end": len(text) + 1, "type": "email"}]}
        spans = []
        start = 0
        while (start := text.find("Éva", start)) != -1:
            spans.append({"start": start, "end": start + 3, "type": "person_name"})
            start += 3
        return {"schema": 1, "spans": spans}


def run(value, rules, detector=None, profile=PROFILE):
    return asyncio.run(mask_selected(value, profile, rules=rules, detector=detector))


def test_empty_and_direct_selection_never_detect():
    value = {"email": "a@example.test", "name": "Éva", "iban": "CH9300762011623852957", "unknown": "Éva", "new": "a@example.test"}
    detector = Detector(failure=True)
    assert run(value, {}, detector) == (value, {})
    result, names = run(value, {("name",): "person_name", ("email",): "email"}, detector)
    assert result["email"] == "[MASKED]" and names[result["name"]] == "Éva"
    assert {k: result[k] for k in ("iban", "unknown", "new")} == {k: value[k] for k in ("iban", "unknown", "new")}
    assert detector.calls == []


def test_selected_lists_only_and_repeated_unicode():
    value = {"rows": [{"text": "Éva meets Éva", "other": "Éva"}, {"text": "Éva", "other": "Éva"}], "copy": "Éva"}
    detector = Detector()
    result, names = run(value, {("rows", "*", "text"): "free_text"}, detector)
    assert detector.calls == [("Éva meets Éva\nÉva", ["email", "iban", "person_name"])]
    assert len(names) == 3 and all(v == "Éva" for v in names.values())
    assert all("Éva" not in row["text"] and row["other"] == "Éva" for row in result["rows"])
    assert result["copy"] == "Éva"


@pytest.mark.parametrize("rules,value", [
    ({"bad": "email"}, {}), ({("",): "email"}, {}), ({("a",): "unknown"}, {}),
    ({("a",): "email", ("a", "b"): "free_text"}, {}),
    ({("a", "b"): "email"}, {"a": []}), ({("a", "*"): "email"}, {"a": {}}),
    ({("a",): "free_text"}, {"a": 3}),
    ({("a",): "email"}, {"a": {"nested": "value"}}),
    ({("a",): "email"}, {"a": ["value"]}),
])
def test_invalid_rules_and_structures_fail(rules, value):
    with pytest.raises(MaskingError, match="invalid_masking_input"):
        run(value, rules)


@pytest.mark.parametrize("detector", [Detector(failure=True), Detector(bad=True)])
def test_detector_failure_is_closed(detector):
    with pytest.raises(MaskingError, match="masking_unavailable"):
        run({"text": "Éva"}, {("text",): "free_text"}, detector)


def test_contract_switch_and_legacy(settings):
    assert masking_contract() == LEGACY
    value = {"email": "a@example.test"}
    assert asyncio.run(mask_value(value, PROFILE, detector=Detector()))[0]["email"] == "[MASKED]"
    settings.DCM_ASSISTANT_MASKING_CONTRACT = FIELD_SELECTION
    assert run(value, {})[0] == value
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "invalid"
    with pytest.raises(ValueError, match="invalid_masking_contract"):
        masking_contract()


def test_disclosure_cache_separates_rules_and_empty(settings, monkeypatch):
    settings.DCM_ASSISTANT_MASKING_CONTRACT = FIELD_SELECTION
    settings.DCM_AI_POLICY_APP_ID = "test"
    settings.DCM_AI_POLICY_ENVIRONMENT = "test"
    monkeypatch.setattr(disclosure, "release_allowed", lambda *args: True)
    monkeypatch.setattr(disclosure, "_profile", lambda category: (ProtectedCategory("context", {}), PROFILE))
    from django_core_micha.assistant import masking_selected
    monkeypatch.setattr(masking_selected, "MaskingDetector", lambda: Detector(failure=True))
    session = DisclosureSession(SimpleNamespace(pk=1))
    value = {"email": "a@example.test", "other": "untouched"}
    async def prepare(rules):
        return await session.prepare(ProtectedPayload("test", "release", "version", value, rules))
    assert asyncio.run(prepare({})) == value
    assert asyncio.run(prepare({("email",): "email"})) == {"email": "[MASKED]", "other": "untouched"}
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "invalid"
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        asyncio.run(prepare({}))


def test_context_scans_additional_strings_once_in_order():
    value = {"name": "Éva", "iban": "CH9300762011623852957", "required": "Éva", "excluded": "Éva", "new": "Éva", "rows": [{"text": "Éva"}], "uuid": "550e8400-e29b-41d4-a716-446655440000", "number": 42, "flag": True, "null": None}
    rules = {("name",): "person_name", ("iban",): "iban", ("required",): "free_text"}
    standard = Detector()
    context = Detector()
    base, _ = asyncio.run(mask_selected(value, PROFILE, rules=rules, detector=standard))
    result, names = asyncio.run(mask_selected(value, PROFILE, rules=rules, detector=context, mode="context", exclusions=(("excluded",),), strict=True))
    assert standard.calls[0][0] == "Éva"
    assert context.calls[0][0] == "Éva\nÉva\nÉva"
    assert len(context.calls) == 1 and base["new"] == "Éva"
    assert result["excluded"] == "Éva" and result["iban"] == "[MASKED]"
    assert result["uuid"] == value["uuid"] and len(names) == 4


def test_mandatory_uuid_text_is_detected_only_under_modes():
    uuid = "550e8400-e29b-41d4-a716-446655440000"
    rules = {("id",): "free_text"}
    released, modes = Detector(), Detector()
    asyncio.run(mask_selected({"id": uuid}, PROFILE, rules=rules, detector=released))
    asyncio.run(mask_selected({"id": uuid, "other": uuid}, PROFILE, rules=rules, detector=modes,
                              mode="context", strict=True))
    assert released.calls == []
    assert modes.calls == [(uuid, ["email", "iban", "person_name"])]


def test_capability_routes_are_authorized_independently(settings):
    from django_core_micha.assistant.masking_modes import (
        MaskingCapability, WorkloadMasking, masking_capability_report)
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_AI_POLICY_APP_ID, settings.DCM_AI_POLICY_ENVIRONMENT = "synthetic", "test"

    def declare(routes):
        settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
            1, "synthetic", "test", {"chat": WorkloadMasking(True, "context", True, routes)})
    declare(None)
    assert masking_capability_report("chat", "anthropic_api")["ready"] is True
    declare(("openai_api",))
    assert masking_capability_report("chat", "openai_api")["ready"] is True
    revoked = masking_capability_report("chat", "anthropic_api")
    assert revoked["ready"] is False and revoked["reason"] == "route_unsupported"
    for bad in ((), ("mcp",), ["openai_api"], ("openai_api", "x")):
        declare(bad)
        assert masking_capability_report("chat", "openai_api")["reason"] == "capability_invalid"


@pytest.mark.parametrize("mode,exclusions,rules", [
    ("unknown", (), {}), ("context", (("a",),), {("a",): "free_text"}),
    ("context", ((),), {("a",): "iban"}), ("context", (("a",), ("a",)), {}),
    ("context", (("",),), {}),
])
def test_mode_invalid_declarations_fail(mode, exclusions, rules):
    with pytest.raises(MaskingError, match="invalid_masking_input"):
        asyncio.run(mask_selected({}, PROFILE, rules=rules, mode=mode, exclusions=exclusions))


def test_mode_requires_real_detector_and_observes_limits():
    baseline = MaskingProfile("baseline", 1, 1, {"iban": False}, False)
    with pytest.raises(MaskingError):
        asyncio.run(mask_selected({"a": "private"}, baseline, rules={("a",): "free_text"}, strict=True))
    with pytest.raises(MaskingError):
        asyncio.run(mask_selected({"a": "private"}, baseline, rules={}, mode="context"))
    detector = Detector()
    with pytest.raises(MaskingError):
        asyncio.run(mask_selected({"a": "x" * 16385}, PROFILE, rules={}, mode="context", detector=detector))
    assert not detector.calls
    for detector in (Detector(failure=True), Detector(bad=True)):
        with pytest.raises(MaskingError) as exc:
            asyncio.run(mask_selected({"a": "Éva"}, PROFILE, rules={}, mode="context", detector=detector))
        assert "Éva" not in str(exc.value)


def test_modes_identical_input_and_new_fields():
    value = {"email": "x@example.test", "iban": "CH9300762011623852957", "note": "Éva", "title": "Éva", "rows": [{"text": "Éva"}], "new": "Éva", "Éva": 7, "flag": True, "empty": None, "uuid": "550e8400-e29b-41d4-a716-446655440000"}
    rules = {("email",): "email", ("iban",): "iban", ("note",): "free_text"}
    types = ["email", "iban", "person_name"]
    standard, context = Detector(), Detector()
    base, _ = asyncio.run(mask_selected(value, PROFILE, rules=rules, detector=standard, strict=True))
    result, names = asyncio.run(mask_selected(value, PROFILE, rules=rules, detector=context, mode="context", strict=True))
    assert standard.calls == [("Éva", types)]
    assert context.calls == [("Éva\nÉva\nÉva\nÉva", types)]
    assert base["title"] == base["new"] == base["rows"][0]["text"] == "Éva"
    assert result["email"] == result["iban"] == "[MASKED]"
    assert all(result[k] in names for k in ("note", "title", "new"))
    assert result["rows"][0]["text"] in names
    assert result["Éva"] == 7 and result["flag"] is True and result["empty"] is None and result["uuid"] == value["uuid"]


def test_context_exclusion_prefix_wildcard_and_mismatch():
    value = {"note": "Éva", "rows": [{"skip": "Éva", "keep": "Éva"}], "subtree": {"a": "Éva"}, "mismatch": "Éva"}
    exclusions = (("rows", "*", "skip"), ("subtree",), ("absent",), ("mismatch", "child"))
    detector = Detector()
    result, _ = asyncio.run(mask_selected(value, PROFILE, rules={("note",): "free_text"}, detector=detector, mode="context", exclusions=exclusions))
    assert detector.calls == [("Éva\nÉva\nÉva", ["email", "iban", "person_name"])]
    assert result["rows"][0]["skip"] == result["subtree"]["a"] == "Éva"
    assert result["mismatch"] != "Éva" and result["note"] != "Éva"
    detector = Detector()
    standard, _ = asyncio.run(mask_selected(value, PROFILE, rules={("note",): "free_text"}, detector=detector, exclusions=exclusions))
    assert detector.calls == [("Éva", ["email", "iban", "person_name"])] and standard["mismatch"] == "Éva"


@pytest.mark.parametrize("kind", ["email", "free_text"])
@pytest.mark.parametrize("exclusion", [("a", "b"), ("a",), ("a", "b", "c"), ()])
def test_exclusion_conflicts_fail_before_detector(kind, exclusion):
    detector = Detector()
    with pytest.raises(MaskingError) as exc:
        asyncio.run(mask_selected({}, PROFILE, rules={("a", "b"): kind}, detector=detector, mode="context", exclusions=(exclusion,)))
    assert exc.value.code == "invalid_masking_input" and detector.calls == []


@pytest.mark.parametrize("exclusions", ["bad", (("x",), ("x",)), ((1,),), (("",),), (["x"],)])
def test_malformed_exclusions_fail_without_calls(exclusions):
    detector = Detector()
    with pytest.raises(MaskingError) as exc:
        asyncio.run(mask_selected({}, PROFILE, rules={}, detector=detector, exclusions=exclusions))
    assert exc.value.code == "invalid_masking_input" and detector.calls == []


def test_unicode_occurrences_and_string_boundaries():
    value = {"selected": "🙂Éva Éva", "other": "🙂Éva Éva", "excluded": "🙂Éva"}
    rules = {("selected",): "free_text"}
    for mode, expected in [("standard", "🙂Éva Éva"), ("context", "🙂Éva Éva\n🙂Éva Éva")]:
        detector = Detector()
        result, names = asyncio.run(mask_selected(value, PROFILE, rules=rules, detector=detector, mode=mode, exclusions=(("excluded",),)))
        assert detector.calls == [(expected, ["email", "iban", "person_name"])]
        assert result["selected"].startswith("🙂") and result["selected"].count("[NAME_") == 2
        assert result["excluded"] == value["excluded"]
        assert (result["other"] == value["other"]) == (mode == "standard")
        assert len(names) == (2 if mode == "standard" else 4)


def test_empty_context_and_profile_guards():
    detector = Detector()
    value = {"empty": "", "uuid": "550e8400-e29b-41d4-a716-446655440000", "n": 3}
    assert asyncio.run(mask_selected(value, object(), rules={}, detector=detector)) == (value, {})
    assert asyncio.run(mask_selected(value, PROFILE, rules={}, detector=detector, mode="context")) == (value, {})
    assert detector.calls == []
    for bad in (b"private", float("nan")):
        with pytest.raises(MaskingError):
            asyncio.run(mask_selected({"x": bad}, PROFILE, rules={}, detector=detector, mode="context"))
    baseline = MaskingProfile("baseline", 1, 1, {"iban": False}, False)
    assert asyncio.run(mask_selected({"x": "plain"}, baseline, rules={("x",): "free_text"}, detector=detector))[0] == {"x": "plain"}
    with pytest.raises(MaskingError):
        asyncio.run(mask_selected({"x": "Éva"}, baseline, rules={("x",): "person_name"}, detector=detector))
    no_restore = MaskingProfile("context", 1, 1, {"person_name": False}, True)
    masked, names = asyncio.run(mask_selected({"x": "Éva"}, no_restore, rules={("x",): "person_name"}, detector=detector))
    assert masked == {"x": "[MASKED]"} and names == {} and detector.calls == []


@pytest.mark.parametrize("span", [{"start": -1, "end": 1, "type": "person_name"}, {"start": "0", "end": 1, "type": "person_name"}, {"start": 0, "end": 1, "type": "unknown"}])
def test_invalid_detector_spans_never_return_partial(span):
    class BadDetector(Detector):
        async def detect(self, text, types):
            self.calls.append((text, types))
            return {"schema": 1, "spans": [span]}
    detector = BadDetector()
    with pytest.raises(MaskingError) as exc:
        asyncio.run(mask_selected({"x": "Éva"}, PROFILE, rules={}, detector=detector, mode="context"))
    assert detector.calls == [("Éva", ["email", "iban", "person_name"])]
    assert "Éva" not in str(exc.value) and "Éva" not in exc.value.code


def test_sessions_recheck_cache_and_exclusions(settings, monkeypatch):
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
    from django_core_micha.assistant import masking_selected
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_AI_POLICY_APP_ID = settings.DCM_AI_POLICY_ENVIRONMENT = "session-test"
    current = ["standard"]
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = lambda: MaskingCapability(1, "session-test", "session-test", {"chat": WorkloadMasking(True, current[0], True)}) if current[0] else None
    monkeypatch.setattr(disclosure, "release_allowed", lambda *args: True)
    config = [ProtectedCategory("context", {})]
    monkeypatch.setattr(disclosure, "_profile", lambda category: (config[0], PROFILE))
    detector = Detector()
    monkeypatch.setattr(masking_selected, "MaskingDetector", lambda: detector)
    disclosure._cache.clear()
    payload = ProtectedPayload("cat", "release", "version", {"text": "Éva"})
    def session():
        return DisclosureSession(SimpleNamespace(pk=1), workload="chat", route="openai_api")
    first = session()
    assert first.mode() == "standard"
    assert asyncio.run(first.prepare(payload)) == {"text": "Éva"} and detector.calls == []
    current[0] = "context"
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        first.mode()
    second = session()
    assert asyncio.run(second.prepare(payload))["text"] != "Éva"
    assert detector.calls == [("Éva", ["email", "iban", "person_name"])]
    config[0] = ProtectedCategory("context", {}, (("text",),))
    assert asyncio.run(second.prepare(payload)) == {"text": "Éva"} and len(detector.calls) == 1
    current[0] = None
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        asyncio.run(second.prepare(payload))
    for contract in ("legacy", "field_selection"):
        settings.DCM_ASSISTANT_MASKING_CONTRACT = contract
        assert session().mode() is None
        with pytest.raises(DriverError, match="protected_content_unavailable"):
            asyncio.run(session().prepare(ProtectedPayload("cat", "release", "version", {}, exclusions=())))


@pytest.mark.parametrize("surface", ["context", "mcp"])
def test_context_surface_splits_payloads_and_preserves_positions(settings, monkeypatch, surface):
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
    from django_core_micha.assistant.disclosure import ProtectedInputSpec
    from django_core_micha.assistant import masking_selected
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_AI_POLICY_APP_ID = settings.DCM_AI_POLICY_ENVIRONMENT = "surface-test"
    workload, route = ("chat", "openai_api") if surface == "context" else ("mcp", "mcp")
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "surface-test", "surface-test", {workload: WorkloadMasking(True, "context", True)})
    monkeypatch.setattr(disclosure, "release_allowed", lambda *args: True)
    monkeypatch.setattr(disclosure, "_profile", lambda category: (ProtectedCategory("context", {("value",): "free_text"} if category == "inner" else {}), PROFILE))
    detector = Detector()
    monkeypatch.setattr(masking_selected, "MaskingDetector", lambda: detector)
    disclosure._cache.clear()
    session = DisclosureSession(SimpleNamespace(pk=1), workload=workload, route=route)
    value = {"plain": "Éva shell", "items": [7, ProtectedPayload("inner", "r", "v", {"value": "Éva payload"}), None]}
    if surface == "context":
        session.bind_context(ProtectedInputSpec("outer", "r", "v"))
        result = asyncio.run(session.prepare_context_surface(value))
    else:
        result = asyncio.run(session.mask_surface(value, category="outer", rules={}, exclusions=()))
    assert detector.calls == [("Éva shell", ["email", "iban", "person_name"]), ("Éva payload", ["email", "iban", "person_name"])]
    assert "Éva" not in result["plain"] and "Éva" not in result["items"][1]["value"]
    assert result["items"][0] == 7 and result["items"][2] is None
