import io
import json
import urllib.error
from io import BytesIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from django_core_micha.ai_policy import app_config
from django_core_micha.ai_policy.ai_guard import AIUsageDenied, reserve
from django_core_micha.ai_policy.app_config import ConfigError, validate_config
from django_core_micha.ai_policy.app_config_sync import sync_app_config
from django_core_micha.ai_policy.models import AIConfigState
from django_core_micha.ai_policy.transport import EnrollmentTransport
from django_core_micha.ai_policy.tests.ai_config_support import SELLING, caps, config_body

pytestmark = pytest.mark.django_db

BCO = override_settings(DCM_AI_POLICY_BASE_URL="https://bco.test", DCM_AI_POLICY_ENROLLMENT_CREDENTIAL="cred",
                        DCM_AI_POLICY_APP_ID="test-app", DCM_AI_POLICY_ENVIRONMENT="test")


class FakeTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.sent_etags = []

    def get_config(self, etag=None):
        self.sent_etags.append(etag)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


@BCO
def test_sync_stores_the_state_and_serves_it_to_the_readers():
    transport = FakeTransport((config_body(catalogue=SELLING, groups=caps(user=7)), "etag-1"))
    assert sync_app_config(transport=transport) == "updated"
    row = AIConfigState.objects.get()
    assert row.etag == "etag-1" and "unknown_future_field" not in row.body
    assert app_config.served() is True
    assert [m["id"] for m in app_config.models()] == ["m-std"]
    assert app_config.providers() == {"openai": "acct-1"}
    assert app_config.default_model() == "m-std"
    assert app_config.operator_subscription() is False
    assert app_config.group_cap_usd("user") == 7
    assert app_config.prices()["m-std"]["usd_per_million_output"] == 10
    assert app_config.catalogue() == SELLING and app_config.sells() is True


@BCO
def test_unchanged_state_is_answered_without_a_write():
    body = config_body()
    transport = FakeTransport((body, "etag-1"), (None, "etag-1"), (body, "etag-1"))
    sync_app_config(transport=transport)
    stamp = AIConfigState.objects.get().fetched_at
    assert sync_app_config(transport=transport) == "unchanged"  # 304
    assert sync_app_config(transport=transport) == "unchanged"  # identical body and ETag
    assert transport.sent_etags == [None, "etag-1", "etag-1"]
    assert AIConfigState.objects.get().fetched_at == stamp


@BCO
def test_transport_failure_or_invalid_body_keeps_the_last_good_copy():
    transport = FakeTransport((config_body(), "etag-1"), RuntimeError("policy_transport_error"),
                              ({**config_body(), "served": "yes"}, "etag-2"))
    sync_app_config(transport=transport)
    with pytest.raises(RuntimeError):
        sync_app_config(transport=transport)
    with pytest.raises(ConfigError):
        sync_app_config(transport=transport)
    assert AIConfigState.objects.get().etag == "etag-1" and app_config.served() is True


@BCO
def test_first_sync_failing_denies_every_call_not_served(django_user_model):
    with pytest.raises(RuntimeError):
        sync_app_config(transport=FakeTransport(RuntimeError("policy_transport_error")))
    assert app_config.current_config() is None and app_config.served() is False
    user = django_user_model.objects.create_user("nobody")
    with pytest.raises(AIUsageDenied) as denied:
        reserve(user, reference="r1", purpose="chat", model="m-std", max_input_tokens=1, max_output_tokens=1)
    assert denied.value.code == "not_served"


@pytest.mark.parametrize("change", [
    {"served": "yes"},
    {"models": [{"id": "m", "family": "openai", "tier": "huge", "efforts": ["low"], "default_effort": "low"}]},
    {"models": [{"id": "m-std", "family": "openai", "tier": "standard", "efforts": [], "default_effort": "low"}]},
    {"models": [{"id": "m-std", "family": "openai", "tier": "standard", "efforts": ["low"], "default_effort": "high"}]},
    {"groups": caps(user=-1)},
    {"groups": caps(user=True)},
    {"groups": {"user": {"monthly_cap_usd": 1}}},
    {"default_model": "unreleased"},
    {"prices": {"m-std": {"usd_per_million_input": 1}}},
    {"catalogue": "none"},
])
def test_validator_is_strict_on_the_known_fields(change):
    with pytest.raises(ConfigError):
        validate_config(config_body(**change))


def test_validator_accepts_audio_prices_and_ignores_unknown_fields():
    audio = {"usd_per_audio_second": 0.001, "tokens_per_audio_second": 2}
    checked = validate_config(config_body(prices={"m-std": config_body()["prices"]["m-std"], "stt": audio}))
    assert checked["prices"]["stt"] == audio and "unknown_future_field" not in checked


@BCO
@pytest.mark.parametrize("change", [{"app_id": "other-app"}, {"environment": "other-env"}])
def test_body_for_another_app_or_environment_is_refused_and_not_stored(change):
    with pytest.raises(ConfigError) as refused:
        sync_app_config(transport=FakeTransport((config_body(**change), "etag-1")))
    assert refused.value.code == "app_config_target_mismatch"
    assert not AIConfigState.objects.exists()


@pytest.mark.parametrize("missing", ["DCM_AI_POLICY_APP_ID", "DCM_AI_POLICY_ENVIRONMENT"])
def test_bco_without_a_configured_target_refuses_the_body(missing):
    with BCO, override_settings(**{missing: ""}):
        with pytest.raises(ConfigError) as refused:
            sync_app_config(transport=FakeTransport((config_body(), "etag-1")))
        assert refused.value.code == "app_config_target_unconfigured"
        assert not AIConfigState.objects.exists()
        assert app_config.current_config() is None


@override_settings(DCM_AI_POLICY_BASE_URL="https://example.test", DCM_AI_POLICY_ENROLLMENT_CREDENTIAL="cred")
def test_transport_refuses_a_response_from_another_url():
    class Redirected(_Response):
        def geturl(self):
            return "https://elsewhere.test/api/app-config/"

    class Opener:
        def open(self, request, timeout):
            return Redirected(b'{"served": true}', {})

    with pytest.raises(RuntimeError, match="invalid_policy_redirect"):
        EnrollmentTransport(opener=Opener()).get_config()


def _keep_test_connection(monkeypatch):
    """The command closes stale connections after each run; that would close the test database connection."""
    monkeypatch.setattr("django_core_micha.ai_policy.management.commands.sync_ai_policy.close_old_connections",
                        lambda: None)


@BCO
def test_command_runs_the_new_sync(monkeypatch):
    _keep_test_connection(monkeypatch)
    transport = FakeTransport((config_body(), "etag-1"))
    monkeypatch.setattr("django_core_micha.ai_policy.app_config_sync.EnrollmentTransport", lambda: transport)
    call_command("sync_ai_policy")
    assert AIConfigState.objects.get().etag == "etag-1"
    monkeypatch.setattr("django_core_micha.ai_policy.app_config_sync.EnrollmentTransport",
                        lambda: FakeTransport(RuntimeError("policy_transport_error")))
    with pytest.raises(CommandError):
        call_command("sync_ai_policy")


def test_local_state_file_is_read_when_no_bco_is_configured(tmp_path, monkeypatch):
    _keep_test_connection(monkeypatch)
    path = tmp_path / "state.json"
    path.write_text(json.dumps(config_body(catalogue=SELLING)))
    with override_settings(DCM_AI_CONFIG_FILE=str(path)):
        assert app_config.served() is True and app_config.sells() is True
        call_command("sync_ai_policy")
        assert not AIConfigState.objects.exists()
        path.write_text("{not json")
        assert app_config.current_config() is None and app_config.served() is False
    with override_settings(DCM_AI_CONFIG_FILE=""), pytest.raises(CommandError):
        call_command("sync_ai_policy")


class _Response(BytesIO):
    def __init__(self, body, headers):
        super().__init__(body)
        self.headers = headers


@override_settings(DCM_AI_POLICY_BASE_URL="https://example.test", DCM_AI_POLICY_ENROLLMENT_CREDENTIAL="cred")
def test_transport_sends_if_none_match_and_reads_etag_and_304():
    class Opener:
        def __init__(self):
            self.requests = []

        def open(self, request, timeout):
            self.requests.append(request)
            if request.get_header("If-none-match"):
                raise urllib.error.HTTPError(request.full_url, 304, "Not Modified", {"ETag": '"v1"'}, io.BytesIO(b""))
            return _Response(b'{"served": true}', {"ETag": '"v1"'})

    opener = Opener()
    transport = EnrollmentTransport(opener=opener)
    assert transport.get_config() == ({"served": True}, '"v1"')
    assert transport.get_config('"v1"') == (None, '"v1"')
    assert opener.requests[0].full_url == "https://example.test/api/app-config/"
    assert opener.requests[0].get_header("Authorization") == "Bearer cred"
    assert opener.requests[0].get_header("If-none-match") is None
