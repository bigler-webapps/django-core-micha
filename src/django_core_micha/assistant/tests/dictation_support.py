"""Shared setup of the dictation tests: the switch, a served configuration with the speech route, a simulated provider
and recordings generated at run time with ffmpeg (no binary fixture exists; such tests skip without ffmpeg)."""
import json
import shutil
import struct
import subprocess
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.ai_policy.tests.ai_config_support import PRICE
from django_core_micha.assistant import dictation_audio, dictation_provider, dictation_setting
from django_core_micha.assistant.dictation_views import DictationView
from django_core_micha.assistant.models import AssistantChat

from .release_support import OPENAI_MODEL, install_release

SPEECH_PRICE = {"usd_per_audio_second": 0.0001, "tokens_per_audio_second": 2}
KEY = "el-test-key-not-real"
FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg and ffprobe are not installed")
MARKER = b"RECORDING-MARKER-7f3a"
SPOKEN = "the spoken words marker 91c2"


@pytest.fixture
def person(db):
    return get_user_model().objects.create_user(username="dictating-person", password="secret")


@pytest.fixture
def chat(person):
    return AssistantChat.objects.create(owner=person)


@pytest.fixture
def enabled(settings, monkeypatch, db):
    """``enabled(**breaks)``: dictation on and available; each argument breaks one condition of ``available``.

    ``tools`` False: no audio tools; ``key`` the provider key; ``served`` and ``caps`` the central configuration;
    ``priced`` False: no speech price. Other arguments go into the switch setting.
    """
    def turn_on(*, tools=True, key=KEY, priced=True, served=True, caps=None, **switch):
        monkeypatch.setattr(dictation_setting, "tools_present", lambda: tools)
        settings.DCM_ASSISTANT_DICTATION = {"provider": "elevenlabs", "api_key_setting": "ELEVENLABS_API_KEY", **switch}
        settings.ELEVENLABS_API_KEY = key
        prices = {OPENAI_MODEL: dict(PRICE), **({"elevenlabs": dict(SPEECH_PRICE)} if priced else {})}
        install_release(settings, served=served, prices=prices, **({"caps": caps} if caps is not None else {}))
    return turn_on


class FakeResponse:
    def __init__(self, status, body):
        self.status, self.body = status, body

    def read(self, limit=None):
        return self.body if limit is None else self.body[:limit]


class Provider:
    """The simulated ElevenLabs: counts connections, keeps what was sent, answers or fails as told."""

    def __init__(self, monkeypatch, *, status=200, body=None, connect_error=None, send_error=None, answer_error=None):
        self.status, self.connect_error, self.send_error, self.answer_error = status, connect_error, send_error, answer_error
        self.body = body if body is not None else b'{"text": "  %s  ", "language_code": "eng", "words": []}' % SPOKEN.encode()
        self.connections, self.sent = 0, []
        monkeypatch.setattr(dictation_provider, "_connect", self._connect)

    def _connect(self):
        self.connections += 1
        if self.connect_error:
            raise self.connect_error
        return self

    sock = SimpleNamespace(settimeout=lambda seconds: None)

    def request(self, method, path, body=None, headers=None):
        if self.send_error:
            raise self.send_error
        self.sent.append(SimpleNamespace(method=method, path=path, body=body, headers=dict(headers or {})))

    def getresponse(self):
        if self.answer_error:
            raise self.answer_error
        return FakeResponse(self.status, self.body)

    def close(self):
        pass


def multipart_fields(body, content_type):
    """``{name: bytes}`` of a multipart body built by the provider call."""
    boundary = content_type.split("boundary=")[1].encode()
    fields = {}
    for part in body.split(b"--" + boundary)[1:-1]:
        head, _, value = part.partition(b"\r\n\r\n")
        name = head.split(b'name="')[1].split(b'"')[0].decode()
        fields[name] = value[:-2]  # the CRLF before the next boundary
    return fields


def fixed_measure(monkeypatch, seconds="3.250"):
    """Recordings count as accepted and ``seconds`` long without ffmpeg; the upload itself goes to the provider."""
    monkeypatch.setattr(dictation_audio, "inspect_recording", lambda data: dictation_audio.Recording(
        data, "audio/webm", "webm", Decimal(seconds)))


def fake_tools(monkeypatch, *, codec="opus", seconds=2, packets=None, error=None):
    """The audio tools simulated for ``dictation_audio``: no ffmpeg needed. Returns the calls made.

    ``packets`` are the lines of the packet listing; by default one packet at the start of the file.
    """
    calls = []
    lines = packets if packets is not None else [f"pts_time=0.000000|duration_time={seconds}|size=10|pos=0"]

    def run(args, *, timeout, **kwargs):
        calls.append(SimpleNamespace(args=args, timeout=timeout))
        if error:
            raise error
        if args[0] == "ffmpeg":
            output = bytes(int(seconds * dictation_audio.SAMPLE_RATE) * 2)
        elif "stream=codec_type,codec_name" in args:
            output = json.dumps({"streams": [{"codec_type": "audio", "codec_name": codec}]}).encode()
        else:
            output = "".join(f"{line}\r\n" for line in lines).encode()
        return subprocess.CompletedProcess(args, 0, stdout=output)

    monkeypatch.setattr(dictation_audio, "subprocess", SimpleNamespace(
        run=run, PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired))
    return calls


def post_recording(person, chat, data=MARKER, *, name="audio", content_type="audio/webm"):
    request = APIRequestFactory().post(f"/assistant/chats/{chat.pk}/dictation/",
                                       {name: SimpleUploadedFile("rec.webm", data, content_type=content_type)},
                                       format="multipart")
    if person is not None:
        force_authenticate(request, user=person)
    return DictationView.as_view()(request, chat_id=chat.pk)


def _ffmpeg(args, output="pipe:1"):
    done = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", *args, output], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=True)
    return done.stdout


def sine(seconds):
    return ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]


# the timestamps jump by 600 seconds after second 2
TIMESTAMP_JUMP = ("-af", "asetpts='if(gt(T,2),PTS+600/TB,PTS)'")


def webm_opus(seconds, filters=()):
    """A WebM written to a pipe, as a browser records it: no length in the header."""
    return _ffmpeg(sine(seconds) + [*filters, "-c:a", "libopus", "-f", "webm"])


def ogg_opus(seconds):
    return _ffmpeg(sine(seconds) + ["-c:a", "libopus", "-f", "ogg"])


def mp4_aac(seconds, filters=()):
    """A fragmented MP4, as Safari records it."""
    return _ffmpeg(sine(seconds) + [*filters, "-c:a", "aac", "-movflags",
                                    "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4"])


def mp4_opus(seconds):
    """A fragmented MP4 with Opus, as current Chrome records it."""
    return _ffmpeg(sine(seconds) + ["-c:a", "libopus", "-strict", "-2", "-movflags",
                                    "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4"])


def mp4_faststart(tmp_path, seconds):
    """An MP4 with its index in front of the audio, written to a file."""
    path = tmp_path / "faststart.mp4"
    _ffmpeg(sine(seconds) + ["-c:a", "aac", "-movflags", "+faststart"], output=str(path))
    return path.read_bytes()


def matroska(codec_args, inputs):
    return _ffmpeg(inputs + codec_args + ["-f", "matroska"])


def webm_claiming(tmp_path, real_seconds, claimed_seconds):
    """A WebM of ``real_seconds`` whose header says ``claimed_seconds`` (the Duration element is overwritten)."""
    path = tmp_path / "claim.webm"
    _ffmpeg(sine(real_seconds) + ["-c:a", "libopus"], output=str(path))
    data = path.read_bytes()
    marker = b"\x44\x89\x88"  # Duration: an 8-byte float in milliseconds
    at = data.index(marker) + len(marker)
    return data[:at] + struct.pack(">d", claimed_seconds * 1000.0) + data[at + 8:]


def mp4_with_edit_list_claiming(tmp_path, real_seconds, claimed_seconds):
    """An MP4 of ``real_seconds`` with its index in front, whose edit list says ``claimed_seconds``."""
    path = tmp_path / "edit.mp4"
    _ffmpeg(sine(real_seconds) + ["-c:a", "aac", "-movflags", "+faststart"], output=str(path))
    data = path.read_bytes()
    version = data.index(b"elst") + 4
    assert data[version] == 0  # 4-byte fields
    at = version + 8  # behind version/flags and the entry count: segment_duration, in milliseconds
    return data[:at] + struct.pack(">I", int(claimed_seconds * 1000)) + data[at + 4:]
