import json
import logging
import threading
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from django_core_micha.assistant.masking_detector import MaskingDetector, MaskingError
from django_core_micha.assistant import rotation_confirmation as rotation


controls = {}


@pytest.fixture
def detector(settings):
    requests = []
    failures = []
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append((self.path, self.headers, self.rfile.read(int(self.headers["Content-Length"]))))
            if (self.headers.get("X-Detector-Challenge") or "").startswith("fail") or (failures and len(requests) <= failures[0]):
                self.send_response(503)
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"schema":1,"spans":[]}')
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings.DCM_ASSISTANT_MASKING_DETECTOR_URL = f"http://127.0.0.1:{server.server_port}"
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CREDENTIAL = "private-credential"
    controls[id(requests)] = failures
    yield requests
    controls.pop(id(requests))
    server.shutdown()
    server.server_close()
    thread.join()


def test_serving_confirmation_once_and_ordinary_request(detector, settings, monkeypatch):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE = "private-challenge"
    monkeypatch.setattr(rotation.sys, "argv", ["gunicorn"])
    monkeypatch.setattr(rotation, "_started_pid", None)
    immediate(monkeypatch)
    rotation.start_confirmation()
    rotation.start_confirmation()
    assert len(detector) == 1
    path, headers, body = detector[0]
    assert path == "/v1/detect"
    assert headers.get_all("X-Detector-Challenge") == ["private-challenge"]
    assert headers["Authorization"] == "Bearer private-credential"
    assert json.loads(body) == {"schema": 1, "text": rotation.SYNTHETIC_TEXT, "types": ["person_name"]}
    MaskingDetector()._detect("safe", ["person_name"])
    assert detector[1][1].get_all("X-Detector-Challenge") is None
    assert detector[1][2] == b'{"schema": 1, "text": "safe", "types": ["person_name"]}'


def immediate(monkeypatch):
    original = threading.Thread
    class Thread:
        def __new__(cls, *args, **kwargs):
            if kwargs.get("target") is not rotation._confirm:
                return original(*args, **kwargs)
            return super().__new__(cls)
        def __init__(self, target, args, **kwargs):
            self.target, self.args = target, args
        def start(self):
            self.target(*self.args)
    monkeypatch.setattr(rotation.threading, "Thread", Thread)


@pytest.mark.parametrize("challenge,argv", [
    (None, ["gunicorn"]), ("", ["gunicorn"]), ("bad value", ["gunicorn"]),
    ("a" * 15, ["gunicorn"]), ("a" * 129, ["gunicorn"]),
    ("?" * 16, ["gunicorn"]), ("private-challenge", ["manage.py", "migrate"]),
    ("private-challenge", ["python", "manage.py", "migrate"]),
])
def test_no_start_for_invalid_or_nonserving(detector, settings, monkeypatch, challenge, argv):
    starts = []
    monkeypatch.delenv("DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE", raising=False)
    if challenge is None:
        monkeypatch.delattr(settings, "DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE", raising=False)
    else:
        settings.DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE = challenge
    monkeypatch.setattr(rotation.sys, "argv", argv)
    monkeypatch.setattr(rotation.threading, "Thread", lambda **kwargs: starts.append(kwargs))
    rotation.start_confirmation()
    assert starts == []
    assert detector == []


@pytest.mark.parametrize("challenge", ["non-ascii-ä" * 3, "a" * 129, "a" * 15, "bad\nvalue" * 4, "with space" * 3,
                                       "quote'chars" * 3, "pad=pad=pad=pad="])
def test_invalid_challenge_never_sent(detector, challenge):
    with pytest.raises(MaskingError, match="^masking_unavailable$") as exc:
        MaskingDetector()._detect(rotation.SYNTHETIC_TEXT, ["person_name"], challenge=challenge)
    assert challenge not in str(exc.value)
    assert not detector


def test_bounded_failures_and_safe_diagnostics(detector, settings, monkeypatch, caplog):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE = "private-challenge"
    monkeypatch.setattr(rotation.time, "sleep", lambda _: None)
    with caplog.at_level(logging.DEBUG):
        rotation._confirm("fail-0123456789abcdef")
    assert len(detector) == 3
    assert all(h.get("X-Detector-Challenge") == "fail-0123456789abcdef" for _, h, _ in detector)
    for value in ("fail-0123456789abcdef", "private-challenge", "private-credential", rotation.SYNTHETIC_TEXT):
        assert value not in caplog.text
    assert MaskingDetector()._detect("safe", ["person_name"])["spans"] == []


def test_timeout_is_bounded(settings, monkeypatch):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_URL = "http://127.0.0.1:1"
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CREDENTIAL = "private-credential"
    calls = []
    class Opener:
        def open(self, request, timeout):
            calls.append(timeout)
            raise TimeoutError("private-challenge private-credential " + rotation.SYNTHETIC_TEXT)
    monkeypatch.setattr("django_core_micha.assistant.masking_detector.urllib.request.build_opener", lambda *args: Opener())
    monkeypatch.setattr(rotation.time, "sleep", lambda _: None)
    rotation._confirm("private-challenge")
    assert calls == [5.0, 5.0, 5.0]  # default detector timeout, never unbounded
    with pytest.raises(MaskingError) as exc:
        MaskingDetector()._detect(rotation.SYNTHETIC_TEXT, ["person_name"], challenge="private-challenge")
    assert str(exc.value) == "masking_unavailable"


def test_app_ready_invokes_confirmation(monkeypatch):
    from django.apps import apps
    calls = []
    monkeypatch.setattr(rotation, "start_confirmation", lambda: calls.append(True))
    apps.get_app_config("dcm_assistant").ready()
    assert calls == [True]


def test_module_server_entry_point(monkeypatch):
    monkeypatch.setattr(rotation.sys, "argv", ["/x/uvicorn/__main__.py", "app:app"])
    monkeypatch.setattr(rotation.sys.modules["__main__"], "__spec__", SimpleNamespace(name="uvicorn.__main__"))
    assert rotation._serving_process()


def test_preload_confirms_only_after_fork(detector, settings, monkeypatch):
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE = "private-challenge"
    monkeypatch.setattr(rotation.sys, "argv", ["gunicorn"])
    monkeypatch.setattr(rotation, "_started_pid", None)
    immediate(monkeypatch)
    frame = SimpleNamespace(function="setup", frame=SimpleNamespace(f_globals={"__name__": "gunicorn.arbiter"}))
    monkeypatch.setattr(rotation.inspect, "stack", lambda: [frame])
    callbacks = []
    monkeypatch.setattr(rotation.os, "register_at_fork", lambda **kw: callbacks.append(kw["after_in_child"]), raising=False)
    rotation.start_confirmation()
    assert len(callbacks) == 1 and detector == []
    monkeypatch.setattr(rotation, "_started_pid", None)
    callbacks[0]()
    assert len(detector) == 1


@pytest.mark.parametrize("module", [False, True])
def test_celery_worker_signals_and_pools(detector, settings, monkeypatch, module):
    signals = SimpleNamespace(worker_process_init=None, worker_ready=None)
    monkeypatch.setitem(rotation.sys.modules, "celery", SimpleNamespace(signals=signals))
    monkeypatch.setitem(rotation.sys.modules, "celery.signals", signals)
    settings.DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE = "private-challenge"
    monkeypatch.setattr(rotation.sys, "argv", ["__main__" if module else "celery", "worker"])
    if module:
        monkeypatch.setattr(rotation.sys.modules["__main__"], "__spec__", SimpleNamespace(name="celery.__main__"))
    class Signal:
        def __init__(self):
            self.handlers = []
        def connect(self, handler, **kwargs):
            self.handlers.append(handler)
    process, ready = Signal(), Signal()
    monkeypatch.setattr(signals, "worker_process_init", process)
    monkeypatch.setattr(signals, "worker_ready", ready)
    monkeypatch.setattr(rotation, "_started_pid", None)
    immediate(monkeypatch)
    rotation.start_confirmation()
    assert process.handlers == [rotation._celery_process_start]
    assert ready.handlers == [rotation._celery_nonfork_start]
    process.handlers[0]()
    assert len(detector) == 1
    for pool in ("solo", "thread", "eventlet", "gevent", "prefork"):
        monkeypatch.setattr(rotation, "_started_pid", None)
        sender = SimpleNamespace(pool=type("Pool", (), {"__module__": "celery.concurrency." + pool})())
        before = len(detector)
        ready.handlers[0](sender)
        assert len(detector) == before + (pool != "prefork")


@pytest.mark.parametrize("failures,expected", [(2, 3), (0, 1)])
def test_retry_stops_at_success(detector, monkeypatch, failures, expected):
    controls[id(detector)].append(failures)
    monkeypatch.setattr(rotation.time, "sleep", lambda _: None)
    rotation._confirm("private-challenge")
    assert len(detector) == expected


@pytest.mark.parametrize("setting,expected", [(None, "environment-token"), ("settings-token-123", "settings-token-123")])
def test_challenge_environment_fallback(detector, settings, monkeypatch, setting, expected):
    monkeypatch.setenv("DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE", "environment-token")
    monkeypatch.delattr(settings, "DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE", raising=False)
    if setting is not None:
        settings.DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE = setting
    monkeypatch.setattr(rotation.sys, "argv", ["gunicorn"])
    monkeypatch.setattr(rotation, "_started_pid", None)
    immediate(monkeypatch)
    rotation.start_confirmation()
    assert len(detector) == 1
    assert detector[0][1]["X-Detector-Challenge"] == expected
