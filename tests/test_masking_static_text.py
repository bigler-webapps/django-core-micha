import asyncio

import pytest

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant.masking import MaskingError, mask_value


PROFILE = MaskingProfile("context", 1, 1, {"email": False, "iban": False}, True)


class Detector:
    def __init__(self):
        self.calls = []

    async def detect(self, text, types):
        self.calls.append(text)
        start = text.find("private")
        spans = [{"start": start, "end": start + 7, "type": "email"}] if start >= 0 else []
        return {"schema": 1, "spans": spans}


def run(value, fields, detector):
    return asyncio.run(mask_value(value, PROFILE, fields=fields, detector=detector))


def test_static_string_bypasses_detector_and_patterns():
    detector = Detector()
    text = "person@example.org DE89370400440532013000"
    assert run({"instructions": text}, {("instructions",): "static_text"}, detector) == ({"instructions": text}, {})
    assert detector.calls == []


@pytest.mark.parametrize("value", [None, 2, False, [], {}])
def test_static_rejects_non_strings(value):
    with pytest.raises(MaskingError, match="invalid_masking_input"):
        run({"text": value}, {("text",): "static_text"}, Detector())


def test_static_array_paths_and_undeclared_fields():
    detector = Detector()
    value = {"rows": [{"text": "person@example.org", "other": "private"}]}
    masked, _ = run(value, {("rows", "*", "text"): "static_text"}, detector)
    assert masked == {"rows": [{"text": "person@example.org", "other": "[MASKED]"}]}
    assert detector.calls == ["other\nprivate"]
