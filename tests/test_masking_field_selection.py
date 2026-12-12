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
