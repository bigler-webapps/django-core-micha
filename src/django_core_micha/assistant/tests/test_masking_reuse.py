"""A searched text is not searched again, and a busy detector is waited for. Synthetic data only."""

import asyncio
import io
import json
import re
import time
import urllib.error
from types import SimpleNamespace

import pytest

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import disclosure, masking, masking_detector, masking_reuse
from django_core_micha.assistant.disclosure import DisclosureSession, ProtectedCategory, ProtectedPayload
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.masking_detector import DetectorBusy, MaskingDetector, MaskingError
from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
from django_core_micha.assistant.masking_selected import mask_selected

NAME = "Synthetic Alice"
TEXT = f"Host: {NAME}"
TYPES = ["person_name"]
PROFILE = MaskingProfile("context", 1, 1, {"person_name": True}, True)
OUTAGE = "synthetic-cache-outage-7f3a"


def found(text):
    return {"schema": 1, "spans": [{"start": match.start(), "end": match.end(), "type": "person_name"}
                                   for match in re.finditer(NAME, text)]}


@pytest.fixture(autouse=True)
def nothing_kept():
    disclosure._cache.clear()


@pytest.fixture
def searched(monkeypatch):
    texts = []

    async def detect(_, text, types):
        texts.append(text)
        return found(text)
    monkeypatch.setattr(MaskingDetector, "detect", detect)
    return texts


@pytest.fixture
def chat_session(settings, monkeypatch):
    settings.DCM_AI_POLICY_APP_ID = settings.DCM_AI_POLICY_ENVIRONMENT = "test"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "test", "test", {"chat": WorkloadMasking(True)})
    category = ProtectedCategory("context", {("details",): "free_text"})
    monkeypatch.setattr(disclosure, "release_allowed", lambda *_: True)
    monkeypatch.setattr(disclosure, "_profile", lambda _: (category, PROFILE))

    def prepare(user=1, chat=1):
        session = DisclosureSession(SimpleNamespace(pk=user), SimpleNamespace(pk=chat),
                                    workload="chat", route="openai_api")
        value = asyncio.run(session.prepare(ProtectedPayload("events", "release", "v1", {"details": TEXT})))
        return value["details"], dict(session.names[0][1])
    return prepare


class FakeCache:
    def __init__(self):
        self.entries, self.timeouts, self.calls, self.down = {}, [], [], set()

    def _call(self, operation):
        self.calls.append(operation)
        if operation in self.down:
            raise ConnectionError(OUTAGE)

    async def aget(self, key):
        self._call("aget")
        return self.entries.get(key)

    async def aset(self, key, value, timeout):
        self._call("aset")
        self.entries[key] = value
        self.timeouts.append(timeout)


@pytest.fixture
def shared(monkeypatch):
    fake = FakeCache()
    monkeypatch.setattr(masking_reuse, "cache", fake)
    return fake


def mask(text, profile=PROFILE):
    return asyncio.run(mask_selected(text, profile, rules={(): "free_text"}))


def test_another_chat_person_and_process_reuse_the_search_with_their_own_names(searched, chat_session):
    first, first_names = chat_session(user=1, chat=1)
    disclosure._cache.clear()  # What another server process starts with.
    second, second_names = chat_session(user=2, chat=2)
    assert searched == [TEXT]
    assert list(first_names.values()) == list(second_names.values()) == [NAME]
    assert first != second and NAME not in first + second
    assert first.startswith("Host: [NAME_") and second.startswith("Host: [NAME_")


def test_changed_text_or_types_are_searched(searched):
    wider = MaskingProfile("context", 1, 1, {"person_name": True, "email": False}, True)
    mask(TEXT)
    mask(TEXT)
    mask(TEXT + "!")
    mask(TEXT, wider)
    assert searched == [TEXT, TEXT + "!", TEXT]


def test_only_the_changed_part_of_a_long_text_is_searched_again(searched):
    lines = [f"entry {number} of the program has the code {number * 7919}" for number in range(300)]
    lines[200] = TEXT
    mask("\n".join(lines))
    parts = len(searched)
    assert parts > 8
    lines[1] = lines[1].upper()  # Same length, far from any cut: one part differs.
    mask("\n".join(lines))
    assert len(searched) == parts + 1
    lines[1] += ", moved to the large hall"  # Longer: the cuts find their old places again.
    masked, _ = mask("\n".join(lines))
    assert parts + 1 < len(searched) <= parts + 1 + parts // 2
    assert NAME not in masked


def test_the_kept_entry_holds_neither_text_nor_name(searched, shared):
    mask(TEXT)
    (key, entry), = shared.entries.items()
    assert not any(part in key + entry for part in ("Host", "Synthetic", "Alice"))
    assert shared.timeouts == [7 * 24 * 60 * 60]


@pytest.mark.parametrize("state", ["unreachable", "broken", "altered", "outside_the_text"])
def test_an_unusable_cache_or_entry_leads_to_a_new_search(searched, shared, caplog, state):
    mask(TEXT)
    (key, entry), = shared.entries.items()
    if state == "unreachable":
        shared.down = {"aget", "aset"}
    elif state == "broken":
        shared.entries[key] = "not json"
    elif state == "altered":
        shared.entries[key] = json.dumps([[], json.loads(entry)[1]])  # The name removed, the old signature kept.
    else:
        # Correctly signed, so only the check against the text can refuse it.
        asyncio.run(masking_reuse.KeptResults(TYPES).save(TEXT, [(0, len(TEXT) + 1, "person_name")]))
    masked, names = mask(TEXT)
    assert searched == [TEXT, TEXT]
    assert NAME not in masked and list(names.values()) == [NAME]
    if state == "unreachable":
        assert "Masking result cache unavailable error=ConnectionError" in caplog.text
        assert not any(secret in caplog.text for secret in (TEXT, NAME, key, OUTAGE))


@pytest.mark.parametrize("change", ["generation", "secret_key"])
def test_a_new_generation_or_secret_key_voids_the_kept_entry(searched, settings, monkeypatch, change):
    mask(TEXT)
    mask(TEXT)
    assert searched == [TEXT]
    if change == "generation":
        monkeypatch.setattr(masking_reuse, "RESULT_GENERATION", masking_reuse.RESULT_GENERATION + 1)
    else:
        settings.SECRET_KEY = "another-synthetic-secret-key"
    masked, _ = mask(TEXT)
    assert searched == [TEXT, TEXT] and NAME not in masked


@pytest.mark.parametrize("down,calls", [({"aget", "aset"}, ["aget"]), ({"aset"}, ["aget", "aset"])])
def test_a_failed_cache_call_leaves_the_cache_alone_for_the_rest_of_the_search(searched, shared, down, calls):
    lines = [f"entry {number} of the program has the code {number * 7919}" for number in range(300)]
    lines[200] = TEXT
    text = "\n".join(lines)
    mask(text)
    every_part = list(searched)
    assert len(every_part) > 1
    searched.clear()
    shared.entries.clear()
    shared.calls.clear()
    shared.down = down
    masked, _ = mask(text)
    assert shared.calls == calls
    assert searched == every_part and NAME not in masked


@pytest.fixture
def short_waits(monkeypatch):
    monkeypatch.setattr(masking, "BUSY_WAIT_FIRST", 0.01)
    monkeypatch.setattr(masking, "BUSY_WAIT_MAX", 0.02)


def failing_detector(monkeypatch, error, times=None):
    attempts = []

    async def detect(_, text, types):
        attempts.append(text)
        if times is None or len(attempts) <= times:
            raise error()
        return found(text)
    monkeypatch.setattr(MaskingDetector, "detect", detect)
    return attempts


def test_a_busy_detector_is_asked_again(monkeypatch, short_waits):
    attempts = failing_detector(monkeypatch, DetectorBusy, times=2)
    masked, _ = mask(TEXT)
    assert len(attempts) == 3 and NAME not in masked


def test_an_entry_that_appears_during_a_busy_wait_is_used(monkeypatch, shared, short_waits):
    asyncio.run(masking_reuse.KeptResults(TYPES).save(TEXT, [(TEXT.index(NAME), len(TEXT), "person_name")]))
    (key, entry), = shared.entries.items()
    shared.entries.clear()
    attempts = []

    async def detect(_, text, types):
        attempts.append(text)
        # Runs after the first lookup has missed, as another request's search would.
        asyncio.get_running_loop().call_soon(shared.entries.__setitem__, key, entry)
        raise DetectorBusy()
    monkeypatch.setattr(MaskingDetector, "detect", detect)
    masked, names = mask(TEXT)
    assert attempts == [TEXT]
    assert NAME not in masked and list(names.values()) == [NAME]


def test_a_lasting_busy_answer_ends_within_the_total_limit(monkeypatch, short_waits, chat_session):
    monkeypatch.setattr(masking, "DETECTOR_TOTAL_TIMEOUT", 0.3)
    attempts = failing_detector(monkeypatch, DetectorBusy)
    started = time.monotonic()
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        chat_session()
    assert len(attempts) > 1 and time.monotonic() - started < 2


def test_an_unavailable_detector_fails_at_once(monkeypatch, chat_session):
    attempts = failing_detector(monkeypatch, MaskingError)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        chat_session()
    assert len(attempts) == 1


@pytest.mark.parametrize("configured,limit", [(None, 9), (2, 6)])
def test_a_request_may_wait_in_the_detectors_queue_on_top_of_its_search_time(settings, monkeypatch, configured, limit):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_URL = "http://localhost:1234"
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CREDENTIAL = "synthetic"
    if configured is None:
        del settings.DCM_ASSISTANT_MASKING_DETECTOR_TIMEOUT
    else:
        settings.DCM_ASSISTANT_MASKING_DETECTOR_TIMEOUT = configured
    limits = []

    class Response(io.BytesIO):
        status = 200

        def geturl(self):
            return "http://localhost:1234/v1/detect"

    class Opener:
        def open(self, request, timeout):
            limits.append(timeout)
            return Response(json.dumps(found(TEXT)).encode())

    async def wait_for(awaitable, timeout):
        limits.append(timeout)
        return await awaitable
    monkeypatch.setattr(masking_detector.urllib.request, "build_opener", lambda *_: Opener())
    monkeypatch.setattr(masking_detector.asyncio, "wait_for", wait_for)
    assert asyncio.run(MaskingDetector().detect(TEXT, TYPES)) == found(TEXT)
    assert limits == [limit, limit]


@pytest.mark.parametrize("status,busy", [(429, True), (503, False), (504, False)])
def test_only_the_busy_status_of_the_detector_counts_as_busy(settings, monkeypatch, status, busy):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_URL = "http://localhost:1234"
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CREDENTIAL = "synthetic"

    class Opener:
        def open(self, request, timeout):
            raise urllib.error.HTTPError(request.full_url, status, "synthetic", {}, None)
    monkeypatch.setattr(masking_detector.urllib.request, "build_opener", lambda *_: Opener())
    with pytest.raises(MaskingError) as refusal:
        asyncio.run(MaskingDetector().detect(TEXT, TYPES))
    assert isinstance(refusal.value, DetectorBusy) is busy
