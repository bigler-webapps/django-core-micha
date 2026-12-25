import logging

import pytest
from django.contrib.auth import get_user_model
from django.core.checks import Error, Warning
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from django_core_micha.ai_policy import ai_guard
from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant import dictation, dictation_audio, dictation_setting
from django_core_micha.assistant.dictation_setting import dictation_check
from django_core_micha.assistant.dictation_views import DictationView
from django_core_micha.assistant.models import AssistantChat
from django_core_micha.assistant.views import AvailabilityView
from django_core_micha.auth.throttles import DictationThrottle

from .dictation_support import (  # noqa: F401
    MARKER, SPOKEN, Provider, chat, enabled, fixed_measure, person, post_recording)
from .release_support import release  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def provider(monkeypatch):
    return Provider(monkeypatch)


@pytest.fixture(autouse=True)
def _measured(monkeypatch):
    fixed_measure(monkeypatch)


def status_of(person):
    request = APIRequestFactory().get("/assistant/status/")
    force_authenticate(request, user=person)
    return AvailabilityView.as_view()(request).data


def refusal(response, status, code):
    assert (response.status_code, response.data) == (status, {"code": code, "error": code})


def test_a_person_with_access_gets_the_text(enabled, person, chat, provider):
    enabled()

    response = post_recording(person, chat)

    assert (response.status_code, response.data) == (200, {"text": SPOKEN})
    assert provider.connections == 1


def test_not_signed_in_is_refused_like_the_other_routes(enabled, chat, provider):
    enabled()

    assert post_recording(None, chat).status_code == 403
    assert provider.connections == 0


def test_a_foreign_chat_is_a_404(enabled, chat, provider):
    enabled()
    stranger = get_user_model().objects.create_user(username="stranger", password="secret")

    assert post_recording(stranger, chat).status_code == 404
    assert provider.connections == 0


def test_a_lost_scope_is_a_404(enabled, person, provider, settings):
    enabled()
    scoped = AssistantChat.objects.create(owner=person, scope="alpha")
    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda user, scope: True
    assert post_recording(person, scoped).status_code == 200

    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda user, scope: False

    assert post_recording(person, scoped).status_code == 404
    assert provider.connections == 1


def test_an_archived_chat_is_a_409_archived(enabled, person, chat, provider):
    enabled()
    AssistantChat.objects.filter(pk=chat.pk).update(archived_at=timezone.now())

    refusal(post_recording(person, chat), 409, "archived")
    assert provider.connections == 0


def test_access_withdrawn_between_check_and_call_releases_the_hold(enabled, person, chat, provider, monkeypatch):
    enabled()
    real_reserve = ai_guard.reserve

    def reserve_then_archive(*args, **kwargs):
        held = real_reserve(*args, **kwargs)
        AssistantChat.objects.filter(pk=chat.pk).update(archived_at=timezone.now())
        return held

    monkeypatch.setattr(ai_guard, "reserve", reserve_then_archive)

    refusal(post_recording(person, chat), 409, "archived")

    row = AIGuardReservation.objects.get()
    assert (row.status, row.release_reason) == ("released", "access_lost")
    assert provider.connections == 0


def test_switched_off_changes_nothing(person, chat, provider, release, settings):
    release()

    assert "dictation" not in status_of(person)
    refusal(post_recording(person, chat), 503, "dictation_unavailable")
    assert provider.connections == 0
    assert dictation_check(None) == []


def test_the_status_names_the_offer_when_everything_holds(enabled, person):
    enabled()

    assert status_of(person)["dictation"] == {"available": True, "provider": "elevenlabs", "max_seconds": 60}


@pytest.mark.parametrize("broken", [{"key": ""}, {"tools": False}, {"served": False}, {"priced": False}])
def test_each_missing_condition_makes_dictation_unavailable(broken, enabled, person, chat, provider):
    enabled(**broken)

    assert status_of(person)["dictation"] == {"available": False, "provider": "elevenlabs", "max_seconds": 60}
    refusal(post_recording(person, chat), 503, "dictation_unavailable")
    assert provider.connections == 0


def test_a_token_price_on_the_route_is_no_speech_price(enabled, person, settings):
    enabled()
    from django_core_micha.ai_policy.tests.ai_config_support import PRICE, store_config
    store_config(prices={"elevenlabs": dict(PRICE)}, models=[], default_model="", providers={})

    assert status_of(person)["dictation"]["available"] is False


@pytest.mark.parametrize("value", [
    "elevenlabs", [], {}, {"provider": "elevenlabs"}, {"api_key_setting": "ELEVENLABS_API_KEY"},
    {"provider": "whisper", "api_key_setting": "ELEVENLABS_API_KEY"},
    {"provider": "elevenlabs", "api_key_setting": "elevenlabs_api_key"},
    {"provider": "elevenlabs", "api_key_setting": 7},
    {"provider": "elevenlabs", "api_key_setting": "ELEVENLABS_API_KEY", "model": ""},
    {"provider": "elevenlabs", "api_key_setting": "ELEVENLABS_API_KEY", "language": "sw"},
])
def test_a_wrong_or_incomplete_setting_fails_the_system_check(value, settings):
    settings.DCM_ASSISTANT_DICTATION = value

    found = dictation_check(None)

    assert found and all(isinstance(item, Error) and item.id == "dcm_assistant.E010" for item in found)
    assert dictation_setting.configured() is None


def test_a_complete_setting_passes_and_the_model_defaults_to_scribe_v2(enabled, settings):
    enabled(tools=True)

    assert [item for item in dictation_check(None) if isinstance(item, Error)] == []
    assert dictation_setting.configured().model == "scribe_v2"
    settings.DCM_ASSISTANT_DICTATION = {**settings.DCM_ASSISTANT_DICTATION, "model": "scribe_v3"}
    assert dictation_setting.configured().model == "scribe_v3"


def test_an_empty_key_and_missing_ffmpeg_are_warnings_that_say_why(enabled, monkeypatch):
    enabled(key="")
    monkeypatch.setattr(dictation_audio.shutil, "which", lambda tool: None)

    found = dictation_check(None)

    assert {item.id for item in found} == {"dcm_assistant.W010", "dcm_assistant.W011"}
    assert all(isinstance(item, Warning) for item in found)
    assert any(item.msg.startswith("ffmpeg and ffprobe not found") for item in found)


def test_the_warning_names_ffprobe_when_only_it_is_missing(enabled, monkeypatch):
    enabled()
    monkeypatch.setattr(dictation_audio.shutil, "which", lambda tool: None if tool == "ffprobe" else "/usr/bin/ffmpeg")

    (warning,) = dictation_check(None)

    assert warning.id == "dcm_assistant.W011" and warning.msg.startswith("ffprobe not found on PATH")


def test_a_key_with_surrounding_whitespace_is_sent_stripped(enabled, person, chat, provider):
    enabled(key="  el-test-key-not-real\n")

    assert post_recording(person, chat).status_code == 200
    assert provider.sent[0].headers["xi-api-key"] == "el-test-key-not-real"


def test_the_route_is_reached_through_url_resolution(enabled, person, chat, provider, settings):
    enabled()
    settings.ROOT_URLCONF = "django_core_micha.assistant.urls"
    client = APIClient()
    client.force_authenticate(user=person)

    response = client.post(f"/assistant/chats/{chat.pk}/dictation/",
                           {"audio": SimpleUploadedFile("rec.webm", MARKER, content_type="audio/webm")},
                           format="multipart")

    assert (response.status_code, response.data) == (200, {"text": SPOKEN})


def test_scope_access_revoked_between_reserve_and_call_is_a_404_and_releases_the_hold(
        enabled, person, provider, monkeypatch, settings):
    enabled()
    scoped = AssistantChat.objects.create(owner=person, scope="alpha")
    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda user, scope: True
    real_reserve = ai_guard.reserve

    def reserve_then_revoke(*args, **kwargs):
        held = real_reserve(*args, **kwargs)
        settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda user, scope: False
        return held

    monkeypatch.setattr(ai_guard, "reserve", reserve_then_revoke)

    assert post_recording(person, scoped).status_code == 404

    row = AIGuardReservation.objects.get()
    assert (row.status, row.release_reason) == ("released", "access_lost")
    assert provider.connections == 0


def test_a_failing_access_check_releases_the_hold_under_its_own_reason(
        enabled, person, chat, provider, monkeypatch):
    enabled()
    real_check, checks = dictation.usable_chat, []

    def fail_the_second_time(user, chat_id):
        checks.append(chat_id)
        if len(checks) > 1:
            raise RuntimeError("database gone")
        return real_check(user, chat_id)

    monkeypatch.setattr(dictation, "usable_chat", fail_the_second_time)

    refusal(post_recording(person, chat), 502, "dictation_failed")

    row = AIGuardReservation.objects.get()
    assert (row.status, row.release_reason) == ("released", "access_check_failed")
    assert provider.connections == 0


def test_an_unexpected_error_answers_only_its_code(enabled, person, chat, provider, monkeypatch, caplog):
    enabled()
    caplog.set_level(logging.DEBUG)

    def explode(data):
        raise RuntimeError(f"{SPOKEN} {MARKER.decode()}")

    monkeypatch.setattr(dictation_audio, "inspect_recording", explode)

    response = post_recording(person, chat)

    refusal(response, 502, "dictation_failed")
    assert SPOKEN not in caplog.text and MARKER.decode() not in caplog.text
    assert provider.connections == 0


def test_no_answer_of_the_route_may_be_stored(enabled, person, chat, provider, settings):
    enabled()
    settings.REST_FRAMEWORK = {"DEFAULT_THROTTLE_RATES": {"assistant_dictation": "3/hour"}}

    success = post_recording(person, chat)
    refused = post_recording(person, chat, name="file")
    wrong_type = APIRequestFactory().post(f"/assistant/chats/{chat.pk}/dictation/", {"audio": "AAAA"}, format="json")
    force_authenticate(wrong_type, user=person)
    not_multipart = DictationView.as_view()(wrong_type, chat_id=chat.pk)
    throttled = post_recording(person, chat)

    answers = (success, refused, not_multipart, throttled)
    assert [r.status_code for r in answers] == [200, 415, 415, 429]
    assert [r["Cache-Control"] for r in answers] == ["no-store"] * 4
    assert int(throttled["Retry-After"]) > 0


def test_the_rate_falls_back_to_120_an_hour_when_the_app_names_other_rates_only(settings):
    settings.REST_FRAMEWORK = {"DEFAULT_THROTTLE_RATES": {"user": "5/hour"}}

    assert DictationThrottle().get_rate() == "120/hour"


def test_recordings_are_throttled_per_person_with_a_default_of_120_an_hour(
        enabled, person, chat, provider, settings):
    enabled()
    assert DictationThrottle().get_rate() == "120/hour"
    settings.REST_FRAMEWORK = {"DEFAULT_THROTTLE_RATES": {"assistant_dictation": "2/hour"}}

    codes = [post_recording(person, chat).status_code for _ in range(3)]
    other = get_user_model().objects.create_user(username="other-speaker", password="secret")
    other_chat = AssistantChat.objects.create(owner=other)
    third = post_recording(person, chat)

    assert codes == [200, 200, 429]
    refusal(third, 429, "throttled")
    assert post_recording(other, other_chat).status_code == 200
    assert provider.connections == 3
