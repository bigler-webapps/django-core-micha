"""The one ElevenLabs speech-to-text call of a dictation.

It sends the recording and the recognition parameters and nothing else: no chat, project, name or user
identifier. The language is detected by the provider; speaker labels, times and sound descriptions are switched
off. There is no retry.

The socket timeouts bound single operations only, so a trickling provider could go on without end. The exchange
(connect, send, answer) therefore runs in a thread of its own and has a wall-clock limit of 30 seconds; then its
connection is broken off and, if it is not connected yet, it may not send any more.

The caller learns only whether anything reached the provider: ``NotReached`` (release the hold) or ``Reached``
(settle it). Neither carries provider text, and nothing here logs a recording, a text or a provider answer.
"""
import http.client
import json
import logging
import secrets
import socket
import ssl
import threading

log = logging.getLogger(__name__)

HOST = "api.elevenlabs.io"
PATH = "/v1/speech-to-text"
CONNECT_TIMEOUT = 5  # these three: per socket operation
SEND_TIMEOUT = 10
ANSWER_TIMEOUT = 15
EXCHANGE_SECONDS = 30  # wall clock for connect, send and answer together
_UNWIND_SECONDS = 1  # for the thread to end once its connection is broken off
MAX_ANSWER_BYTES = 1024 * 1024
# What is asked of the provider besides the file; the language is left out, so it is detected.
PARAMETERS = {"tag_audio_events": "false", "diarize": "false", "timestamps_granularity": "none"}


class NotReached(Exception):
    """Nothing usable reached the provider: the hold is released. ``code`` is the refusal for the client."""

    def __init__(self, code, reason):
        super().__init__(code)
        self.code, self.reason = code, reason


class Reached(Exception):
    """The recording was sent and the outcome is unknown or unusable: the hold is settled as an estimate."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _connect():
    connection = http.client.HTTPSConnection(HOST, timeout=CONNECT_TIMEOUT, context=ssl.create_default_context())
    connection.connect()
    return connection


def _close(connection):
    try:
        connection.close()
    except Exception as exc:  # the outcome of the call stands
        log.warning("Dictation connection could not be closed (%s)", type(exc).__name__)


def _break_off(sock):
    """Wake a thread blocked on the socket. The plain socket call leaves the TLS state to that thread."""
    try:
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    except (OSError, TypeError):
        pass  # already closed, or no real socket


class _Exchange:
    """Connect, send and answer, run in a thread so that the caller can stop waiting.

    Of a failure only the class is kept: the exception itself would hold frames with the recording.
    """

    def __init__(self, body, headers):
        self.body, self.headers = body, headers
        self.sock = self.status = self.failure = None
        self.sent = False
        self.answer = b""
        self._abandoned = False
        self._lock = threading.Lock()

    def run(self):
        connection = None
        try:
            connection = _connect()
            with self._lock:
                if self._abandoned:  # the caller gave up while connecting: nothing may be sent any more
                    return
                self.sock = connection.sock
            self._converse(connection)
        except BaseException as exc:
            self.failure = type(exc)
        finally:
            if connection is not None:
                _close(connection)

    def _converse(self, connection):
        self.sock.settimeout(SEND_TIMEOUT)
        connection.request("POST", PATH, body=self.body, headers=self.headers)
        self.sent = True
        self.sock.settimeout(ANSWER_TIMEOUT)
        response = connection.getresponse()
        self.status = response.status
        if self.status == 200:
            self.answer = response.read(MAX_ANSWER_BYTES + 1)

    def abandon(self):
        with self._lock:
            self._abandoned = True
        if self.sock is not None:
            _break_off(self.sock)


def _exchange(body, headers):
    """``(status, answer)`` of the one request; ``NotReached`` or ``Reached`` when there is no answer in time."""
    exchange = _Exchange(body, headers)
    worker = threading.Thread(target=exchange.run, name="dictation-provider", daemon=True)
    worker.start()
    worker.join(EXCHANGE_SECONDS)
    late = worker.is_alive()
    if late:
        exchange.abandon()
        worker.join(_UNWIND_SECONDS)  # so that ``sent`` is final
    if not late and exchange.failure is None:
        return exchange.status, exchange.answer
    timed_out = late or issubclass(exchange.failure, (TimeoutError, socket.timeout))
    code = "dictation_timeout" if timed_out else "dictation_failed"
    cause = "time limit" if late else exchange.failure.__name__
    if exchange.sent:
        log.warning("Dictation provider gave no answer (%s)", cause)
        raise Reached(code)
    if exchange.sock is None:
        log.warning("Dictation provider not reached (%s)", cause)
        raise NotReached(code, "provider_unreachable")
    log.warning("Dictation upload failed (%s)", cause)  # an unfinished upload cannot have been processed
    raise NotReached(code, "upload_failed")


def _multipart(recording, model):
    boundary = secrets.token_hex(16)
    fields = {"model_id": model, **PARAMETERS}
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
             for name, value in fields.items()]
    parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio.{recording.extension}"'
                  f'\r\nContent-Type: {recording.content_type}\r\n\r\n').encode())
    parts += [recording.data, f"\r\n--{boundary}--\r\n".encode()]
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _answer_text(answer):
    """The trimmed ``text`` of the provider's answer, or None when the answer is unusable."""
    if len(answer) > MAX_ANSWER_BYTES:
        return None
    try:
        text = json.loads(answer)["text"]
    except Exception:  # also nesting too deep to parse (RecursionError): the recording was sent all the same
        return None
    return text.strip() if isinstance(text, str) else None


def transcribe(recording, *, api_key, model):
    """The plain text the provider recognised (possibly empty); raises ``NotReached`` or ``Reached``."""
    body, content_type = _multipart(recording, model)
    status, answer = _exchange(body, {"xi-api-key": api_key, "Content-Type": content_type,
                                      "Accept": "application/json", "User-Agent": "django-core-micha"})
    if status != 200:
        log.warning("Dictation provider refused the recording (HTTP %s)", status)
        raise NotReached("dictation_failed", "provider_refused")
    text = _answer_text(answer)
    if text is None:
        log.warning("Dictation provider answer unusable")
        raise Reached("dictation_failed")
    return text
