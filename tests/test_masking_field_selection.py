import asyncio
from types import SimpleNamespace

import pytest

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import disclosure
from django_core_micha.assistant.disclosure import DisclosureSession, ProtectedCategory, ProtectedPayload
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.masking_detector import MaskingError
from django_core_micha.assistant.masking_selected import mask_selected

PROFILE = MaskingProfile("context", 1, 1, {"email": False, "iban": False, "person_name": True}, True)
TYPES = ["email", "iban", "person_name"]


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


def declare_chat(settings, app="test"):
    """Standard masking declared ready for the chat workload on the paid routes."""
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
    settings.DCM_AI_POLICY_APP_ID = settings.DCM_AI_POLICY_ENVIRONMENT = app
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, app, app, {"chat": WorkloadMasking(True)})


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
    assert detector.calls == [("Éva meets Éva\nÉva", TYPES)]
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


def test_an_empty_selection_masks_nothing():
    value = {"email": "a@example.test"}
    detector = Detector(failure=True)
    assert run(value, {}, detector)[0] == value
    assert detector.calls == []


@pytest.mark.parametrize("marker", ["static_text", "amount", "booking_date", "value_date", "currency"])
def test_legacy_markers_select_nothing(marker):
    # The removed legacy markers are not rule kinds any more: a field is masked only when a real rule selects it.
    value = {"email": "a@example.test", "text": "Éva", "amount": 45, "booking_date": "2026-01-01", "currency": "CHF"}
    detector = Detector(failure=True)
    assert run(value, {("text",): marker, ("amount",): marker}, detector) == (value, {})
    assert detector.calls == []


def test_a_static_text_tool_spec_has_no_effect_on_the_chat_tool_path(settings):
    from django_core_micha.assistant.hooks import ToolSpec
    declare_chat(settings)
    tool = ToolSpec("lookup", "Lookup", "Lookup", {}, lambda *_: None, static_text=(("text",),), effect="read")
    session = DisclosureSession(SimpleNamespace(pk=1), workload="chat", route="openai_api")
    value = {"text": "Éva", "email": "a@example.test"}
    # `static_text` is accepted for old declarations but selects nothing: the result passes unmasked and unscanned.
    assert asyncio.run(session.prepare_tool_content(value, tool.masking)) == value
    assert asyncio.run(session.prepare_tool_content(json_text(value), tool.masking)) == json_text(value)


def json_text(value):
    import json
    return json.dumps(value, ensure_ascii=False)


def test_disclosure_cache_separates_rules_and_empty(settings, monkeypatch):
    declare_chat(settings)
    monkeypatch.setattr(disclosure, "release_allowed", lambda *args: True)
    monkeypatch.setattr(disclosure, "_profile", lambda category: (ProtectedCategory("context", {}), PROFILE))
    from django_core_micha.assistant import masking_selected
    monkeypatch.setattr(masking_selected, "MaskingDetector", lambda: Detector(failure=True))
    disclosure._cache.clear()
    session = DisclosureSession(SimpleNamespace(pk=1), workload="chat", route="openai_api")
    value = {"email": "a@example.test", "other": "untouched"}

    async def prepare(rules):
        return await session.prepare(ProtectedPayload("test", "release", "version", value, rules))
    assert asyncio.run(prepare({})) == value
    assert asyncio.run(prepare({("email",): "email"})) == {"email": "[MASKED]", "other": "untouched"}
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        asyncio.run(prepare({}))


def test_mandatory_uuid_text_is_detected_only_when_strict():
    uuid = "550e8400-e29b-41d4-a716-446655440000"
    rules = {("id",): "free_text"}
    relaxed, strict = Detector(), Detector()
    asyncio.run(mask_selected({"id": uuid}, PROFILE, rules=rules, detector=relaxed))
    asyncio.run(mask_selected({"id": uuid, "other": uuid}, PROFILE, rules=rules, detector=strict, strict=True))
    assert relaxed.calls == []
    assert strict.calls == [(uuid, TYPES)]


def test_capability_routes_are_authorized_independently(settings):
    from django_core_micha.assistant.masking_modes import (
        MaskingCapability, WorkloadMasking, masking_capability_report)
    settings.DCM_AI_POLICY_APP_ID, settings.DCM_AI_POLICY_ENVIRONMENT = "synthetic", "test"

    def declare(routes):
        settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
            1, "synthetic", "test", {"chat": WorkloadMasking(True, "standard", True, routes)})
    declare(None)
    assert masking_capability_report("chat", "anthropic_api")["ready"] is True
    declare(("openai_api",))
    assert masking_capability_report("chat", "openai_api")["ready"] is True
    revoked = masking_capability_report("chat", "anthropic_api")
    assert revoked["ready"] is False and revoked["reason"] == "route_unsupported"
    for bad in ((), ("mcp",), ["openai_api"], ("openai_api", "x")):
        declare(bad)
        assert masking_capability_report("chat", "openai_api")["reason"] == "capability_invalid"


@pytest.mark.parametrize("exclusions,rules", [
    ((("a",),), {("a",): "free_text"}),
    (((),), {("a",): "iban"}), ((("a",), ("a",)), {}),
    ((("",),), {}),
])
def test_invalid_exclusion_declarations_fail(exclusions, rules):
    with pytest.raises(MaskingError, match="invalid_masking_input"):
        asyncio.run(mask_selected({}, PROFILE, rules=rules, exclusions=exclusions))


def test_selected_text_needs_a_real_detector_and_observes_limits():
    baseline = MaskingProfile("baseline", 1, 1, {"iban": False}, False)
    with pytest.raises(MaskingError):
        asyncio.run(mask_selected({"a": "private"}, baseline, rules={("a",): "free_text"}, strict=True))
    detector = Detector()
    with pytest.raises(MaskingError):
        asyncio.run(mask_selected({"a": "x" * 16385}, PROFILE, rules={("a",): "free_text"}, detector=detector))
    assert not detector.calls
    for detector in (Detector(failure=True), Detector(bad=True)):
        with pytest.raises(MaskingError) as exc:
            asyncio.run(mask_selected({"a": "Éva"}, PROFILE, rules={("a",): "free_text"}, detector=detector))
        assert "Éva" not in str(exc.value)


def test_standard_masks_only_selected_fields_and_new_fields_stay_open():
    value = {"email": "x@example.test", "iban": "CH9300762011623852957", "note": "Éva", "title": "Éva", "rows": [{"text": "Éva"}], "new": "Éva", "Éva": 7, "flag": True, "empty": None, "uuid": "550e8400-e29b-41d4-a716-446655440000"}
    rules = {("email",): "email", ("iban",): "iban", ("note",): "free_text"}
    standard = Detector()
    result, names = asyncio.run(mask_selected(value, PROFILE, rules=rules, detector=standard, strict=True))
    assert standard.calls == [("Éva", TYPES)]
    assert result["title"] == result["new"] == result["rows"][0]["text"] == "Éva"
    assert result["email"] == result["iban"] == "[MASKED]" and result["note"] in names
    assert result["Éva"] == 7 and result["flag"] is True and result["empty"] is None and result["uuid"] == value["uuid"]


def test_exclusions_never_widen_what_is_masked():
    value = {"note": "Éva", "rows": [{"skip": "Éva", "keep": "Éva"}], "subtree": {"a": "Éva"}, "mismatch": "Éva"}
    exclusions = (("rows", "*", "skip"), ("subtree",), ("absent",), ("mismatch", "child"))
    detector = Detector()
    standard, _ = asyncio.run(mask_selected(value, PROFILE, rules={("note",): "free_text"}, detector=detector, exclusions=exclusions))
    assert detector.calls == [("Éva", TYPES)]
    assert standard["mismatch"] == standard["rows"][0]["skip"] == standard["subtree"]["a"] == "Éva"
    assert standard["note"] != "Éva"


@pytest.mark.parametrize("kind", ["email", "free_text"])
@pytest.mark.parametrize("exclusion", [("a", "b"), ("a",), ("a", "b", "c"), ()])
def test_exclusion_conflicts_fail_before_detector(kind, exclusion):
    detector = Detector()
    with pytest.raises(MaskingError) as exc:
        asyncio.run(mask_selected({}, PROFILE, rules={("a", "b"): kind}, detector=detector, exclusions=(exclusion,)))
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
    detector = Detector()
    result, names = asyncio.run(mask_selected(value, PROFILE, rules=rules, detector=detector, exclusions=(("excluded",),)))
    assert detector.calls == [("🙂Éva Éva", TYPES)]
    assert result["selected"].startswith("🙂") and result["selected"].count("[NAME_") == 2
    assert result["excluded"] == value["excluded"] and result["other"] == value["other"]
    assert len(names) == 2


def test_empty_rules_and_profile_guards():
    detector = Detector()
    value = {"empty": "", "uuid": "550e8400-e29b-41d4-a716-446655440000", "n": 3}
    assert asyncio.run(mask_selected(value, object(), rules={}, detector=detector)) == (value, {})
    assert asyncio.run(mask_selected(value, PROFILE, rules={}, detector=detector)) == (value, {})
    assert detector.calls == []
    for bad in (b"private", float("nan")):
        with pytest.raises(MaskingError):
            asyncio.run(mask_selected({"x": bad}, PROFILE, rules={("x",): "free_text"}, detector=detector))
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
        asyncio.run(mask_selected({"x": "Éva"}, PROFILE, rules={("x",): "free_text"}, detector=detector))
    assert detector.calls == [("Éva", TYPES)]
    assert "Éva" not in str(exc.value) and "Éva" not in exc.value.code


def test_sessions_recheck_cache_and_exclusions(settings, monkeypatch):
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
    from django_core_micha.assistant import masking_selected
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
    # Any mode but Standard is refused, also for a session that already resolved Standard.
    current[0] = "context"
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        first.mode()
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        asyncio.run(session().prepare(payload))
    current[0] = "standard"
    config[0] = ProtectedCategory("context", {("text",): "free_text"})
    second = session()
    assert asyncio.run(second.prepare(payload))["text"] != "Éva"
    assert detector.calls == [("Éva", TYPES)]
    # An exclusion that covers a selected field is a refusal, never a silent skip.
    config[0] = ProtectedCategory("context", {("text",): "free_text"}, (("text",),))
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        asyncio.run(second.prepare(payload))
    current[0] = None
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        asyncio.run(second.prepare(payload))


def test_nested_payloads_are_prepared_in_place(settings, monkeypatch):
    from django_core_micha.assistant import masking_selected
    declare_chat(settings, "surface-test")
    monkeypatch.setattr(disclosure, "release_allowed", lambda *args: True)
    monkeypatch.setattr(disclosure, "_profile", lambda category: (ProtectedCategory("context", {("value",): "free_text"}), PROFILE))
    detector = Detector()
    monkeypatch.setattr(masking_selected, "MaskingDetector", lambda: detector)
    disclosure._cache.clear()
    session = DisclosureSession(SimpleNamespace(pk=1), workload="chat", route="openai_api")
    value = {"plain": "Éva shell", "items": [7, ProtectedPayload("inner", "r", "v", {"value": "Éva payload"}), None]}
    result = asyncio.run(session.prepare(value))
    assert detector.calls == [("Éva payload", TYPES)]
    assert result["plain"] == "Éva shell" and "Éva" not in result["items"][1]["value"]
    assert result["items"][0] == 7 and result["items"][2] is None
