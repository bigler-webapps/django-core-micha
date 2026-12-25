import subprocess
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.parsers import MultiPartParser
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant import dictation_audio
from django_core_micha.assistant.dictation_errors import DictationError
from django_core_micha.assistant.dictation_views import DictationView

from .dictation_support import (  # noqa: F401
    FFMPEG, SPOKEN, TIMESTAMP_JUMP, Provider, chat, enabled, fake_tools, fixed_measure, matroska, mp4_aac,
    mp4_faststart, mp4_opus, mp4_with_edit_list_claiming, multipart_fields, needs_ffmpeg, ogg_opus, person,
    post_recording, sine, webm_claiming, webm_opus)

pytestmark = pytest.mark.django_db

MAX = dictation_audio.MAX_BYTES
WEBM_MAGIC = b"\x1a\x45\xdf\xa3"


def refused(data):
    with pytest.raises(DictationError) as caught:
        dictation_audio.inspect_recording(data)
    return caught.value.code


@needs_ffmpeg
@pytest.mark.parametrize("make, content_type", [
    (webm_opus, "audio/webm"),  # Chrome and Edge, desktop and phone; no length in the header
    (ogg_opus, "audio/ogg"),  # Firefox
    (mp4_aac, "audio/mp4"),  # Safari, desktop and phone
    (mp4_opus, "audio/mp4"),  # current Chrome, where it records MP4
])
def test_the_recordings_of_the_browsers_are_accepted_and_measured(make, content_type):
    data = make(2)

    recording = dictation_audio.inspect_recording(data)

    assert recording.data == data and recording.content_type == content_type
    assert Decimal("1.8") <= recording.seconds <= Decimal("2.3")


@needs_ffmpeg
def test_a_recording_a_little_over_the_limit_is_tolerated_and_a_longer_one_is_not():
    assert dictation_audio.inspect_recording(webm_opus(61.5)).seconds > 60
    assert refused(webm_opus(63)) == "audio_too_long"


@needs_ffmpeg
def test_the_length_comes_from_the_audio_and_not_from_the_header(tmp_path):
    lying = webm_claiming(tmp_path, real_seconds=70, claimed_seconds=5)

    assert refused(lying) == "audio_too_long"


@needs_ffmpeg
def test_an_edit_list_does_not_shorten_the_measured_length(tmp_path):
    recording = dictation_audio.inspect_recording(mp4_with_edit_list_claiming(tmp_path, 40, claimed_seconds=1))

    assert Decimal("39.8") <= recording.seconds <= Decimal("40.3")


@needs_ffmpeg
def test_two_mp4_files_in_a_row_are_measured_with_both_parts():
    recording = dictation_audio.inspect_recording(mp4_aac(2) + mp4_aac(40))

    assert Decimal("41.8") <= recording.seconds <= Decimal("42.3")


@needs_ffmpeg
def test_a_recording_with_almost_nothing_in_it_is_no_speech():
    assert refused(webm_opus(0.05)) == "no_speech"


@pytest.mark.parametrize("data", [b"", b"just some text", b"RIFF\x24\x00\x00\x00WAVEfmt ", b"\x89PNG\r\n\x1a\n" + bytes(64)])
def test_what_is_no_known_container_is_refused_without_a_tool(data):
    assert refused(data) == "unsupported_audio"


@pytest.mark.parametrize("size", [MAX + 1, 5 * 1024 * 1024])
def test_a_recording_above_4_mib_is_refused_before_anything_else(size):
    assert refused(WEBM_MAGIC + bytes(size - 4)) == "audio_too_large"


BROKEN = {  # generated when the test runs
    "webm signature, nothing behind it": lambda: WEBM_MAGIC + bytes(2000),
    "truncated mp4": lambda: mp4_aac(2)[:40],
    "video only": lambda: matroska(["-c:v", "mpeg4"], ["-f", "lavfi", "-i", "color=c=red:s=64x64:d=1"]),
    "an audio codec no browser records": lambda: matroska(["-c:a", "pcm_s16le"], sine(1)),
}


@needs_ffmpeg
@pytest.mark.parametrize("name", list(BROKEN))
def test_disguised_and_broken_files_are_refused(name):
    assert refused(BROKEN[name]()) == "unsupported_audio"


WEBM = WEBM_MAGIC + bytes(100)  # enough for the simulated tools
MAGIC = {"webm": WEBM_MAGIC, "ogg": b"OggS", "mp4": b"\x00\x00\x00\x18ftyp"}


@pytest.mark.parametrize("container, codec, accepted", [
    ("webm", "opus", True), ("ogg", "opus", True), ("mp4", "aac", True), ("mp4", "opus", True),
    ("webm", "aac", False), ("webm", "vorbis", False), ("ogg", "vorbis", False), ("ogg", "aac", False),
    ("mp4", "mp3", False),
])
def test_container_and_codec_are_accepted_only_as_a_pair(container, codec, accepted, monkeypatch):
    fake_tools(monkeypatch, codec=codec)
    data = MAGIC[container] + bytes(100)

    if accepted:
        assert dictation_audio.inspect_recording(data).seconds == 2
    else:
        assert refused(data) == "unsupported_audio"


def test_a_packet_listing_that_reaches_its_cap_is_refused(monkeypatch):
    monkeypatch.setattr(dictation_audio, "_MAX_PACKETS", 3)
    packet = "pts_time=0.000000|duration_time=0.020000|size=10|pos=0"

    fake_tools(monkeypatch, packets=[packet] * 2)
    assert dictation_audio.inspect_recording(WEBM).seconds == 2
    fake_tools(monkeypatch, packets=[packet] * 3)
    assert refused(WEBM) == "unsupported_audio"


def test_samples_that_are_already_too_long_need_no_packet_listing(monkeypatch):
    calls = fake_tools(monkeypatch, seconds=63)

    assert refused(WEBM) == "audio_too_long"
    assert [call.args[0] for call in calls] == ["ffprobe", "ffmpeg"]


@pytest.mark.parametrize("tail, accepted", [(64 * 1024, True), (64 * 1024 + 1, False)])
def test_bytes_far_behind_the_last_audio_packet_are_refused(tail, accepted, monkeypatch):
    fake_tools(monkeypatch, packets=["pts_time=0.000000|duration_time=2|size=50|pos=54"])  # it ends at byte 104
    data = WEBM + bytes(tail)

    if accepted:
        assert dictation_audio.inspect_recording(data).seconds == 2
    else:
        assert refused(data) == "unsupported_audio"


@pytest.mark.parametrize("packets", [
    # no usable position at all
    ["pts_time=0.000000|duration_time=1|size=100000|pos=N/A", "pts_time=1.000000|duration_time=1|size=100000|pos=-1"],
    # one position for a whole page or cluster
    ["pts_time=0.000000|duration_time=1|size=100000|pos=104", "pts_time=1.000000|duration_time=1|size=100000|pos=104"],
    # a position on the first packet only
    ["pts_time=0.000000|duration_time=1|size=100000|pos=104", "pts_time=1.000000|duration_time=1|size=100000|pos=N/A"],
], ids=["none", "shared", "first only"])
def test_packets_without_their_own_position_do_not_fail_a_good_file(packets, monkeypatch):
    fake_tools(monkeypatch, packets=packets)

    assert dictation_audio.inspect_recording(WEBM + bytes(200_000)).seconds == 2


def test_the_tool_runs_of_one_recording_share_one_deadline(monkeypatch):
    clock = [100.0]
    calls = fake_tools(monkeypatch)
    real_run = dictation_audio.subprocess.run

    def slow_run(args, **kwargs):
        done = real_run(args, **kwargs)
        clock[0] += step
        return done

    monkeypatch.setattr(dictation_audio.subprocess, "run", slow_run)
    monkeypatch.setattr(dictation_audio, "time", SimpleNamespace(monotonic=lambda: clock[0]))

    step = 6
    dictation_audio.inspect_recording(WEBM)
    assert [call.timeout for call in calls] == [15, 9, 3]

    calls.clear()
    step = 16
    assert refused(WEBM) == "dictation_failed"
    assert len(calls) == 1


# The same through the route: whatever is refused never reaches the provider and never reserves anything.

@pytest.fixture
def provider(monkeypatch):
    return Provider(monkeypatch)


def assert_nothing_went_out(provider):
    assert provider.connections == 0 and provider.sent == []
    assert not AIGuardReservation.objects.exists()


@pytest.mark.parametrize("data, status, code", [
    (b"", 415, "unsupported_audio"),
    (b"not audio at all", 415, "unsupported_audio"),
    (WEBM_MAGIC + bytes(MAX), 413, "audio_too_large"),
    (WEBM_MAGIC + bytes(5 * 1024 * 1024), 413, "audio_too_large"),
])
def test_refused_uploads_make_no_provider_call_and_no_reservation(data, status, code, enabled, person, chat, provider):
    enabled()

    response = post_recording(person, chat, data)

    assert (response.status_code, response.data) == (status, {"code": code, "error": code})
    assert_nothing_went_out(provider)


@needs_ffmpeg
def test_a_too_long_recording_through_the_route_makes_no_provider_call(enabled, person, chat, provider, tmp_path):
    enabled()

    response = post_recording(person, chat, webm_claiming(tmp_path, real_seconds=70, claimed_seconds=5))

    assert (response.status_code, response.data["code"]) == (413, "audio_too_long")
    assert_nothing_went_out(provider)


@needs_ffmpeg
@pytest.mark.parametrize("make", [webm_opus, mp4_aac])
def test_a_gap_in_the_timestamps_counts_as_length(make, enabled, person, chat, provider):
    enabled()

    response = post_recording(person, chat, make(4, filters=TIMESTAMP_JUMP))  # 4 s of audio over 604 s

    assert (response.status_code, response.data["code"]) == (413, "audio_too_long")
    assert_nothing_went_out(provider)


@needs_ffmpeg
def test_a_disguised_file_through_the_route_makes_no_provider_call(enabled, person, chat, provider):
    enabled()

    response = post_recording(person, chat, WEBM_MAGIC + bytes(2000))

    assert (response.status_code, response.data["code"]) == (415, "unsupported_audio")
    assert_nothing_went_out(provider)


@needs_ffmpeg
def test_an_accepted_recording_goes_out_unchanged_and_is_billed_by_its_measured_length(
        enabled, person, chat, provider):
    enabled()
    data = webm_opus(2)

    response = post_recording(person, chat, data)

    assert (response.status_code, response.data) == (200, {"text": SPOKEN})
    sent = provider.sent[0]
    assert multipart_fields(sent.body, sent.headers["Content-Type"])["file"] == data
    row = AIGuardReservation.objects.get()
    assert row.status == "settled" and Decimal("1.8") <= Decimal(row.usage["audio_seconds"]) <= Decimal("2.3")


def _post(person, chat, **kwargs):
    request = APIRequestFactory().post(f"/assistant/chats/{chat.pk}/dictation/", **kwargs)
    force_authenticate(request, user=person)
    return DictationView.as_view()(request, chat_id=chat.pk)


def test_anything_but_one_audio_field_in_a_multipart_body_is_refused(enabled, person, chat, provider):
    enabled()
    upload = SimpleUploadedFile("rec.webm", WEBM_MAGIC)

    wrong_name = _post(person, chat, data={"file": upload}, format="multipart")
    extra_field = _post(person, chat, data={"audio": SimpleUploadedFile("rec.webm", WEBM_MAGIC), "chat": "x"},
                        format="multipart")
    no_file = _post(person, chat, data={"audio": "text"}, format="multipart")
    as_json = _post(person, chat, data={"audio": "AAAA"}, format="json")

    assert [(r.status_code, r.data["code"]) for r in (wrong_name, extra_field, no_file, as_json)] == [
        (415, "unsupported_audio")] * 4
    assert_nothing_went_out(provider)


@pytest.mark.parametrize("beside", [lambda: SimpleUploadedFile("first.webm", WEBM_MAGIC), lambda: "text"],
                         ids=["a second file", "a text value"])
def test_anything_beside_the_file_under_audio_is_refused(beside, enabled, person, chat, provider, monkeypatch):
    enabled()
    fixed_measure(monkeypatch)  # the file alone would be accepted

    response = _post(person, chat, data={"audio": [beside(), SimpleUploadedFile("rec.webm", WEBM_MAGIC)]},
                     format="multipart")

    assert (response.status_code, response.data["code"]) == (415, "unsupported_audio")
    assert_nothing_went_out(provider)


@pytest.mark.parametrize("fields", [
    lambda upload: {"audio": upload(), "chat": "x"},
    lambda upload: {"audio": [upload(), upload()]},
    lambda upload: {"audio": upload(), "other": upload()},
], ids=["an extra field", "two files", "a file in another field"])
def test_every_uploaded_file_of_a_refused_request_is_closed(fields, enabled, person, chat, provider, monkeypatch):
    enabled()
    received = []
    real_parse = MultiPartParser.parse

    def keeping_parse(self, *args, **kwargs):
        parsed = real_parse(self, *args, **kwargs)
        received.extend(upload for _, uploads in parsed.files.lists() for upload in uploads)
        return parsed

    monkeypatch.setattr(MultiPartParser, "parse", keeping_parse)

    response = _post(person, chat, data=fields(lambda: SimpleUploadedFile("rec.webm", WEBM_MAGIC)),
                     format="multipart")

    assert response.status_code == 415
    assert received and all(upload.closed for upload in received)


def test_a_declared_length_above_the_limit_is_refused_without_reading_the_body(
        enabled, person, chat, provider, monkeypatch):
    enabled()
    parsed = []
    monkeypatch.setattr(MultiPartParser, "parse", lambda self, *args, **kwargs: parsed.append(True))
    request = APIRequestFactory().post(f"/assistant/chats/{chat.pk}/dictation/",
                                       {"audio": SimpleUploadedFile("rec.webm", WEBM_MAGIC)}, format="multipart")
    request.META["CONTENT_LENGTH"] = str(MAX + 64 * 1024 + 1)
    force_authenticate(request, user=person)

    response = DictationView.as_view()(request, chat_id=chat.pk)

    assert (response.status_code, response.data["code"]) == (413, "audio_too_large")
    assert parsed == []
    assert_nothing_went_out(provider)


@pytest.mark.parametrize("error, status, code", [
    (FileNotFoundError(), 503, "dictation_unavailable"),
    (subprocess.TimeoutExpired("ffprobe", 15), 502, "dictation_failed"),
], ids=["a vanished tool", "a tool that timed out"])
def test_a_failing_audio_tool_refuses_before_anything_goes_out(
        error, status, code, enabled, person, chat, provider, monkeypatch):
    enabled()
    fake_tools(monkeypatch, error=error)

    response = post_recording(person, chat, WEBM)

    assert (response.status_code, response.data) == (status, {"code": code, "error": code})
    assert_nothing_went_out(provider)


SECOND_STREAM = {  # generated when the test runs
    "audio and audio": lambda: matroska(["-map", "0", "-map", "1", "-c:a", "libopus"], sine(1) + sine(1)),
    "audio and video": lambda: matroska(["-c:a", "libopus", "-c:v", "mpeg4"],
                                        sine(1) + ["-f", "lavfi", "-i", "color=c=red:s=64x64:d=1"]),
}


@needs_ffmpeg
@pytest.mark.parametrize("name", list(SECOND_STREAM))
def test_audio_with_a_second_stream_makes_no_provider_call(name, enabled, person, chat, provider):
    enabled()

    response = post_recording(person, chat, SECOND_STREAM[name]())

    assert (response.status_code, response.data["code"]) == (415, "unsupported_audio")
    assert_nothing_went_out(provider)


@needs_ffmpeg
@pytest.mark.parametrize("appended", [
    lambda: webm_opus(2) + ogg_opus(40),
    lambda: ogg_opus(2) + bytes(range(1, 251)) * 410 + ogg_opus(40),
], ids=["an ogg behind a webm", "noise and an ogg behind an ogg"])
def test_audio_appended_behind_the_recording_is_refused(appended, enabled, person, chat, provider):
    enabled()

    response = post_recording(person, chat, appended())

    assert (response.status_code, response.data["code"]) == (415, "unsupported_audio")
    assert_nothing_went_out(provider)


@needs_ffmpeg
def test_long_good_recordings_end_close_enough_to_their_last_packet(tmp_path):
    for data in (webm_opus(55), ogg_opus(55), mp4_aac(55), mp4_opus(55), mp4_faststart(tmp_path, 55)):
        assert Decimal("54.8") <= dictation_audio.inspect_recording(data).seconds <= Decimal("55.3")
