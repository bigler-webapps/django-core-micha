import asyncio
import time

import pytest

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import masking
from django_core_micha.assistant.masking import MaskingError, mask_value


PROFILE = MaskingProfile("context", 1, 1, {"email": False}, True)


class Detector:
    def __init__(self, entity=None, failure=None):
        self.calls = []
        self.entity = entity
        self.failure = failure

    async def detect(self, text, types):
        self.calls.append((text, types))
        if len(self.calls) == 2 and self.failure:
            if self.failure == "malformed":
                return {"schema": 1, "spans": [{"start": 0, "end": len(text) + 1, "type": "email"}]}
            if self.failure == "timeout":
                raise TimeoutError()
            raise RuntimeError()
        spans = []
        if self.entity and self.entity in text:
            start = text.index(self.entity)
            spans.append({"start": start, "end": start + len(self.entity), "type": "email"})
        return {"schema": 1, "spans": spans}


def run(text, detector):
    return asyncio.run(mask_value(text, PROFILE, detector=detector))


def test_single_call_at_limit_and_defaults(settings):
    detector = Detector()
    text = "x" * 1200
    assert run(text, detector) == (text, {})
    assert detector.calls == [(text, ["email"])]


def test_long_text_cuts_at_whitespace_and_overlaps(settings):
    text = ("abcd " * 565)
    detector = Detector()
    assert run(text, detector)[0] == text
    calls = [call[0] for call in detector.calls]
    assert list(map(len, calls)) == [1200, 1200, 625]
    assert calls[0][-100:] == calls[1][:100]
    assert calls[1][-100:] == calls[2][:100]
    assert calls[0][-1].isspace() and calls[1][-1].isspace()


def test_cut_uses_whitespace_before_limit(settings):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS = 200
    text = "x" * 150 + " " + "y" * 250
    detector = Detector()
    run(text, detector)
    assert detector.calls[0][0] == text[:151]
    assert detector.calls[1][0].startswith(text[51:151])


def test_duplicate_overlap_name_matches_single_detection(settings, monkeypatch):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS = 200
    monkeypatch.setattr(masking.secrets, "token_hex", lambda _: "fixed")
    name = "Alice Smith"
    text = "x" * 120 + name + "y" * 200
    profile = MaskingProfile("context", 1, 1, {"person_name": True}, True)

    class NameDetector:
        async def detect(self, chunk, types):
            spans = []
            if name in chunk:
                start = chunk.index(name)
                spans.append({"start": start, "end": start + len(name), "type": "person_name"})
            return {"schema": 1, "spans": spans}

    chunked = asyncio.run(mask_value(text, profile, detector=NameDetector()))
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS = 400
    single = asyncio.run(mask_value(text, profile, detector=NameDetector()))
    assert chunked == single == ("x" * 120 + "[NAME_fixed]" + "y" * 200, {"[NAME_fixed]": name})


def test_unicode_edges_and_duplicate_overlap_merge(settings):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS = 200
    entity = "éva@example.org"
    text = "ü" * 105 + entity + "z" * 180 + entity + "q" * 50
    detector = Detector(entity)
    masked, mapping = run(text, detector)
    assert masked == "ü" * 105 + "[MASKED]" + "z" * 180 + "[MASKED]" + "q" * 50
    assert mapping == {}
    assert detector.calls[0][0][-100:] == detector.calls[1][0][:100]


def test_entity_straddling_cut_detected_in_overlap(settings):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS = 200
    entity = "alice@example.org"
    text = "x" * 195 + entity + "y" * 200
    masked, _ = run(text, Detector(entity))
    assert masked == "x" * 195 + "[MASKED]" + "y" * 200


@pytest.mark.parametrize("failure", ["error", "timeout", "malformed"])
def test_failure_in_any_chunk_fails_closed(settings, failure):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS = 200
    with pytest.raises(MaskingError, match="masking_unavailable"):
        run("x" * 400, Detector(failure=failure))


def test_budget_exhaustion_stops_before_next_call(settings, monkeypatch):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS = 200
    settings.DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT = 1
    times = iter([0, 0, 2])
    monkeypatch.setattr(masking, "monotonic", lambda: next(times))
    detector = Detector()
    with pytest.raises(MaskingError, match="masking_unavailable"):
        run("x" * 400, detector)
    assert len(detector.calls) == 1


def test_stalled_detector_is_cancelled_within_budget(settings):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS = 200
    settings.DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT = 1

    class StalledDetector:
        async def detect(self, text, types):
            await asyncio.sleep(3600)

    started = time.monotonic()
    with pytest.raises(MaskingError, match="masking_unavailable"):
        run("x" * 400, StalledDetector())
    assert time.monotonic() - started < 5


@pytest.mark.parametrize("setting,value", [
    ("DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS", 199),
    ("DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS", 4001),
    ("DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS", 200.5),
    ("DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT", 0),
    ("DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT", 121),
    ("DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT", float("nan")),
])
def test_invalid_settings_fail_closed(settings, setting, value):
    setattr(settings, setting, value)
    detector = Detector()
    with pytest.raises(MaskingError, match="masking_unavailable"):
        run("text", detector)
    assert not detector.calls
