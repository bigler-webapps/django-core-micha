"""Process-local, best-effort detector rotation confirmation."""
import importlib
import inspect
import os
import sys
import threading
import time
from pathlib import Path

from django.conf import settings

from .masking_detector import _CHALLENGE, MaskingDetector, MaskingError

SYNTHETIC_TEXT = "Detector confirmation"
MAX_ATTEMPTS = 3
RETRY_DELAY = 5
_started_pid = None
_lock = threading.Lock()


def _entry_point():
    if not sys.argv:
        return ""
    name = Path(sys.argv[0]).stem.lower()
    if name == "__main__":
        spec = getattr(sys.modules.get("__main__"), "__spec__", None)
        name = (getattr(spec, "name", "") or "").split(".")[0].lower()
    return name


def _serving_process():
    """Allow known server entry points, never arbitrary Django commands."""
    args = sys.argv
    if not args:
        return False
    executable = _entry_point()
    if executable in {"gunicorn", "uvicorn", "daphne"}:
        return True
    if executable in {"python", "python3", "python.exe"} and len(args) > 2 and args[1] == "-m":
        return args[2] in {"gunicorn", "uvicorn", "daphne"}
    return False


def _confirm(challenge):
    for attempt in range(MAX_ATTEMPTS):
        try:
            MaskingDetector()._detect(SYNTHETIC_TEXT, ["person_name"], challenge=challenge)
            return
        except MaskingError:
            if attempt + 1 < MAX_ATTEMPTS:
                time.sleep(RETRY_DELAY)


def _start_thread():
    global _started_pid
    challenge = getattr(settings, "DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE",
                        os.environ.get("DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE", ""))
    if challenge is None or challenge == "":
        return
    if not isinstance(challenge, str) or not _CHALLENGE.fullmatch(challenge):
        return  # refused: an invalid challenge is never sent
    with _lock:
        if _started_pid == os.getpid():
            return
        _started_pid = os.getpid()
    threading.Thread(target=_confirm, args=(challenge,), daemon=True, name="detector-confirmation").start()


def _after_fork():
    global _lock, _started_pid
    _lock = threading.Lock()
    _started_pid = None
    _start_thread()


def start_confirmation():
    executable = _entry_point()
    if executable == "celery" and "worker" in sys.argv[1:]:
        # Celery is the app's own optional worker runtime, not a DCM dependency:
        # only reached when this process is itself a celery worker.
        signals = importlib.import_module("celery.signals")
        signals.worker_process_init.connect(_celery_process_start, weak=False)
        signals.worker_ready.connect(_celery_nonfork_start, weak=False)
        return
    if not _serving_process():
        return
    # Gunicorn --preload loads Django in its arbiter. Only its forked workers
    # may confirm; the normal non-preloaded path starts directly in a worker.
    preloading = any(frame.function == "setup" and frame.frame.f_globals.get("__name__") == "gunicorn.arbiter"
                     for frame in inspect.stack())
    if preloading and hasattr(os, "register_at_fork"):
        os.register_at_fork(after_in_child=_after_fork)
    else:
        _start_thread()


def _celery_process_start(**kwargs):
    _after_fork()


def _celery_nonfork_start(sender, **kwargs):
    pool = getattr(sender, "pool", None)
    if pool is not None and type(pool).__module__ in {
        "celery.concurrency.solo", "celery.concurrency.thread",
        "celery.concurrency.eventlet", "celery.concurrency.gevent",
    }:
        _start_thread()
