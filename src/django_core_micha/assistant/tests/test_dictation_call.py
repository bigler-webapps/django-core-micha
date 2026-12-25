import logging
import tempfile
import threading
from decimal import Decimal

import pytest
from django.apps import apps

from django_core_micha.ai_policy import ai_guard
from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.ai_policy.tests.ai_config_support import caps as group_caps
from django_core_micha.assistant import dictation_provider
from django_core_micha.assistant.models import AssistantChat, AssistantTurn

from .dictation_support import (  # noqa: F401
    KEY, MARKER, SPOKEN, Provider, chat, enabled, fixed_measure, multipart_fields, person, post_recording)

pytestmark = pytest.mark.django_db

PROJECT = "project-ref-1"
MEASURED = Decimal("3.250")


@pytest.fixture(autouse=True)
def _measured(monkeypatch, settings):
    fixed_measure(monkeypatch, str(MEASURED))
    settings.DCM_ASSISTANT_BILLING_PROJECT = lambda user, chat: PROJECT


@pytest.fixture
def guard_calls(monkeypatch):
    calls = []
    for name in ("reserve", "settle", "release"):
        def spy(*args, _real=getattr(ai_guard, name), _name=name, **kwargs):
            calls.append((_name, args, kwargs))
            return _real(*args, **kwargs)
        monkeypatch.setattr(ai_guard, name, spy)
    return calls


def refusal(response, status, code):
    assert (response.status_code, response.data) == (status, {"code": code, "error": code})


def test_exactly_the_recording_and_the_recognition_parameters_go_out(enabled, person, chat, monkeypatch):
    enabled()
    provider = Provider(monkeypatch)

    response = post_recording(person, chat)

    assert (response.status_code, response.data) == (200, {"text": SPOKEN})  # plain text, nothing else
    (sent,) = provider.sent
    assert (sent.method, sent.path) == ("POST", "/v1/speech-to-text")
    assert set(sent.headers) == {"xi-api-key", "Content-Type", "Accept", "User-Agent"}
    assert sent.headers["xi-api-key"] == KEY
    fields = multipart_fields(sent.body, sent.headers["Content-Type"])
    assert fields.pop("file") == MARKER
    assert fields == {"model_id": b"scribe_v2", "tag_audio_events": b"false", "diarize": b"false",
                      "timestamps_granularity": b"none"}  # no language: the provider detects it
    for identifier in (str(chat.pk), person.username, PROJECT):
        assert identifier.encode() not in sent.body and identifier not in str(sent.headers)


def test_the_model_is_a_setting(enabled, person, chat, monkeypatch):
    enabled(model="scribe_v3")
    provider = Provider(monkeypatch)

    post_recording(person, chat)

    sent = provider.sent[0]
    assert multipart_fields(sent.body, sent.headers["Content-Type"])["model_id"] == b"scribe_v3"


def test_a_success_is_reserved_before_the_call_and_settled_once_with_the_project_as_payer(
        enabled, person, chat, monkeypatch, guard_calls):
    enabled()
    provider = Provider(monkeypatch)
    order = []
    monkeypatch.setattr(provider, "request", lambda *args, **kwargs: order.append(len(guard_calls)))

    post_recording(person, chat)

    assert [name for name, *_ in guard_calls] == ["reserve", "settle"] and order == [1]
    _, args, reserve = guard_calls[0]
    assert (args, reserve["purpose"], reserve["model"], reserve["team"]) == ((person,), "dictation", "elevenlabs", PROJECT)
    assert reserve["max_audio_seconds"] == MEASURED
    row = AIGuardReservation.objects.get()
    assert (row.status, row.model, row.purpose, row.usage_estimated) == ("settled", "elevenlabs", "dictation", False)
    assert Decimal(row.usage["audio_seconds"]) == MEASURED and row.price["usd_per_audio_second"] == 0.0001


FAILURES = {
    "provider error": (dict(status=500, body=b'{"detail": "internal marker"}'), 502, "dictation_failed",
                       "released", "provider_refused"),
    "no connection": (dict(connect_error=OSError("no route")), 502, "dictation_failed", "released",
                      "provider_unreachable"),
    "timeout before sending": (dict(connect_error=TimeoutError()), 504, "dictation_timeout", "released",
                               "provider_unreachable"),
    "upload broke off": (dict(send_error=BrokenPipeError()), 502, "dictation_failed", "released", "upload_failed"),
    "timeout while sending": (dict(send_error=TimeoutError()), 504, "dictation_timeout", "released", "upload_failed"),
    "timeout after sending": (dict(answer_error=TimeoutError()), 504, "dictation_timeout", "settled", ""),
    "connection lost after sending": (dict(answer_error=ConnectionResetError()), 502, "dictation_failed",
                                      "settled", ""),
    "answer is no json": (dict(body=b"<html>"), 502, "dictation_failed", "settled", ""),
    "answer without text": (dict(body=b'{"language_code": "eng"}'), 502, "dictation_failed", "settled", ""),
}


@pytest.mark.parametrize("case", list(FAILURES))
def test_each_failure_makes_one_call_and_is_released_or_settled_once(case, enabled, person, chat, monkeypatch,
                                                                    guard_calls):
    options, status, code, state, reason = FAILURES[case]
    enabled()
    provider = Provider(monkeypatch, **options)

    response = post_recording(person, chat)

    refusal(response, status, code)  # no provider text reaches the client
    assert provider.connections == 1  # no retry, also not after a timeout
    row = AIGuardReservation.objects.get()
    assert [name for name, *_ in guard_calls] == ["reserve", "settle" if state == "settled" else "release"]
    assert (row.status, row.release_reason) == (state, reason)
    if state == "settled":  # the outcome is unknown: the measured length is charged as an estimate
        assert row.usage_estimated and Decimal(row.usage["audio_seconds"]) == MEASURED


def test_an_answer_without_words_is_no_speech_and_still_billed(enabled, person, chat, monkeypatch):
    enabled()
    provider = Provider(monkeypatch, body=b'{"text": "  "}')

    refusal(post_recording(person, chat), 422, "no_speech")

    row = AIGuardReservation.objects.get()
    assert (provider.connections, row.status, row.usage_estimated) == (1, "settled", False)


GUARD_CODES = [("monthly_cap_reached", 402), ("insufficient_tokens", 402), ("quota_exceeded", 402),
               ("not_served", 503), ("model_not_released", 503), ("unpriced_route", 503),
               ("project_owner_unavailable", 503), ("accounting_unavailable", 503)]


@pytest.mark.parametrize("code, status", GUARD_CODES)
def test_the_codes_of_the_guard_reach_the_client_unchanged(code, status, enabled, person, chat, monkeypatch):
    enabled()
    provider = Provider(monkeypatch)

    def deny(*args, **kwargs):
        raise ai_guard.AIUsageDenied(code)

    monkeypatch.setattr(ai_guard, "reserve", deny)

    refusal(post_recording(person, chat), status, code)
    assert provider.connections == 0


def test_a_code_nobody_listed_is_answered_as_dictation_failed(enabled, person, chat, monkeypatch):
    enabled()
    provider = Provider(monkeypatch)

    def deny(*args, **kwargs):
        raise ai_guard.AIUsageDenied("a_code_added_later")

    monkeypatch.setattr(ai_guard, "reserve", deny)

    refusal(post_recording(person, chat), 502, "dictation_failed")
    assert provider.connections == 0


def test_a_failing_settlement_gives_no_text_and_logs_no_content(enabled, person, chat, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    enabled()
    provider = Provider(monkeypatch)

    def broken(*args, **kwargs):
        raise RuntimeError(f"{SPOKEN} {MARKER.decode()}")

    monkeypatch.setattr(ai_guard, "settle", broken)

    refusal(post_recording(person, chat), 503, "accounting_unavailable")
    assert provider.connections == 1
    assert SPOKEN not in caplog.text and MARKER.decode() not in caplog.text
    assert AIGuardReservation.objects.get().status not in ("settled", "released")  # the guard closes it later


def test_a_failing_release_keeps_the_refusal_of_the_call(enabled, person, chat, monkeypatch):
    enabled()
    Provider(monkeypatch, status=500)

    def broken(*args, **kwargs):
        raise RuntimeError("ledger gone")

    monkeypatch.setattr(ai_guard, "release", broken)

    refusal(post_recording(person, chat), 502, "dictation_failed")


@pytest.mark.parametrize("body", [
    b'{"text": "%s"}' % (b"x" * dictation_provider.MAX_ANSWER_BYTES),
    b"[" * 500_000,  # too deep to parse: RecursionError
], ids=["above the size cap", "nested too deep"])
def test_an_answer_that_cannot_be_read_is_settled_as_an_estimate(body, enabled, person, chat, monkeypatch,
                                                                 guard_calls):
    enabled()
    Provider(monkeypatch, body=body)

    refusal(post_recording(person, chat), 502, "dictation_failed")

    assert [name for name, *_ in guard_calls] == ["reserve", "settle"]
    row = AIGuardReservation.objects.get()
    assert (row.status, row.usage_estimated) == ("settled", True)


@pytest.mark.parametrize("options, status, estimated", [
    ({}, 200, False),
    ({"answer_error": TimeoutError()}, 504, True),
], ids=["after the answer", "after a timeout"])
def test_a_connection_that_fails_to_close_changes_nothing(options, status, estimated, enabled, person, chat,
                                                         monkeypatch, guard_calls):
    enabled()
    provider = Provider(monkeypatch, **options)

    def broken_close():
        raise OSError("close failed")

    monkeypatch.setattr(provider, "close", broken_close)

    assert post_recording(person, chat).status_code == status

    assert [name for name, *_ in guard_calls] == ["reserve", "settle"]
    assert AIGuardReservation.objects.get().usage_estimated is estimated


def _provider_threads():
    return [thread for thread in threading.enumerate() if thread.name == "dictation-provider"]


@pytest.mark.parametrize("stuck_in, state, reason", [
    ("_connect", "released", "provider_unreachable"),
    ("request", "released", "upload_failed"),
    ("getresponse", "settled", ""),
])
def test_the_whole_exchange_has_a_wall_clock_limit(stuck_in, state, reason, enabled, person, chat, monkeypatch,
                                                   guard_calls):
    enabled()
    provider = Provider(monkeypatch)
    broken_off = threading.Event()  # stands for the socket: breaking it off wakes whoever waits on it
    monkeypatch.setattr(dictation_provider, "EXCHANGE_SECONDS", 0.5)
    monkeypatch.setattr(dictation_provider, "_UNWIND_SECONDS", 0.2)
    monkeypatch.setattr(dictation_provider, "_break_off", lambda sock: broken_off.set())

    def hang(*args, **kwargs):
        broken_off.wait(5)
        if stuck_in == "_connect":
            return provider  # connected, but far too late
        raise ConnectionResetError

    monkeypatch.setattr(dictation_provider if stuck_in == "_connect" else provider, stuck_in, hang)

    response = post_recording(person, chat)
    broken_off.set()
    for thread in _provider_threads():
        thread.join(5)

    refusal(response, 504, "dictation_timeout")
    assert [name for name, *_ in guard_calls] == ["reserve", "settle" if state == "settled" else "release"]
    row = AIGuardReservation.objects.get()
    assert (row.status, row.release_reason) == (state, reason)
    assert len(provider.sent) == (1 if stuck_in == "getresponse" else 0)  # nothing goes out after giving up


def test_a_person_over_the_monthly_limit_is_refused_by_the_real_guard(enabled, person, chat, monkeypatch):
    enabled(caps=group_caps(0, 0, 0))
    provider = Provider(monkeypatch)

    refusal(post_recording(person, chat), 402, "monthly_cap_reached")
    assert provider.connections == 0 and not AIGuardReservation.objects.exists()


def test_a_paying_person_without_tokens_is_refused_by_the_real_guard(enabled, person, chat, monkeypatch, settings):
    settings.DCM_AI_PAID = True
    settings.DCM_ASSISTANT_BILLING_PROJECT = lambda user, chat: None
    enabled()
    provider = Provider(monkeypatch)

    refusal(post_recording(person, chat), 402, "insufficient_tokens")
    assert provider.connections == 0 and not AIGuardReservation.objects.exists()


def test_a_failing_billing_hook_refuses_before_anything_is_reserved(enabled, person, chat, monkeypatch, settings,
                                                                   guard_calls):
    settings.DCM_ASSISTANT_BILLING_PROJECT = lambda user, chat: 1 / 0
    enabled()
    provider = Provider(monkeypatch)

    refusal(post_recording(person, chat), 503, "accounting_unavailable")
    assert provider.connections == 0 and guard_calls == []


def _everything_stored():
    return "\n".join(str(list(model._default_manager.values())) for model in apps.get_models())


def test_nothing_of_the_recording_or_the_text_is_kept_and_nothing_else_changes(
        enabled, person, chat, monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))  # a large upload is spooled to the temporary directory
    enabled()
    big = MARKER + bytes(3 * 1024 * 1024)
    before = AssistantChat.objects.get(pk=chat.pk).updated_at

    Provider(monkeypatch)
    assert post_recording(person, chat, big).status_code == 200
    Provider(monkeypatch, answer_error=TimeoutError(SPOKEN))
    assert post_recording(person, chat, big).status_code == 504
    Provider(monkeypatch, body=b'{"detail": "provider-words-84e1"}', status=422)
    assert post_recording(person, chat, big).status_code == 502
    monkeypatch.setattr(dictation_provider, "_multipart", lambda *a: (_ for _ in ()).throw(RuntimeError(SPOKEN)))
    assert post_recording(person, chat, big).status_code == 502

    seen = caplog.text + _everything_stored()
    for secret in (MARKER.decode(), SPOKEN, "provider-words-84e1"):
        assert secret not in seen
    assert all(record.exc_info is None for record in caplog.records)  # no traceback with a frame to report
    assert list(tmp_path.iterdir()) == []
    assert not AssistantTurn.objects.exists()
    assert AssistantChat.objects.get(pk=chat.pk).updated_at == before
    assert sorted(AIGuardReservation.objects.values_list("status", flat=True)) == ["released", "released", "settled",
                                                                                   "settled"]
