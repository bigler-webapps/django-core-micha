import importlib
import json
import logging
from types import SimpleNamespace as NS

import httpx2
import pytest
from anthropic import AsyncAnthropic
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from openai import AsyncOpenAI
from openai import __version__ as openai_version

from django_core_micha.assistant import completion
from django_core_micha.assistant.drivers.anthropic_api import AnthropicDriver
from django_core_micha.assistant.drivers.base import DriverError, log_protected_provider_error
from django_core_micha.assistant.drivers.openai_api import OpenAIDriver
from django_core_micha.assistant.hooks import ToolSpec

from .release_support import CLAUDE_MODEL, OPENAI_MODEL, model_row, release  # noqa: F401

MODEL = "model-test"
SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}},
          "required": ["answer"], "additionalProperties": False}
# The openai 2 SDK only accepts an httpx client, later majors an httpx2 client; only that module is installed for sure.
OPENAI_HTTP = importlib.import_module("httpx") if int(openai_version.split(".")[0]) == 2 else httpx2
PROVIDERS = {
    "openai": (OpenAIDriver, AsyncOpenAI, OPENAI_HTTP, OPENAI_MODEL),
    "anthropic": (AnthropicDriver, AsyncAnthropic, httpx2, CLAUDE_MODEL),
}


class ProviderFailure(Exception):
    def __init__(self, status_code, body):
        self.status_code = status_code
        self.body = body
        super().__init__(body.get("message", "provider failure") if isinstance(body, dict) else str(body))


@pytest.fixture
def user(release):
    """A real account on a state that releases and prices the test model: the drivers run on the real guard."""
    release(models=[model_row(MODEL)])
    return get_user_model().objects.create_user(username="driver-logging-user", password="secret")


def _run(driver, user):
    async def run():
        return [event async for event in driver.stream(model=MODEL, messages=[], user=user)]

    return run


def _openai_driver(error):
    from django_core_micha.assistant.drivers import openai_api

    async def fail(**kwargs):
        raise error
    return openai_api.OpenAIDriver(NS(responses=NS(create=fail)))


def _anthropic_driver(error):
    from django_core_micha.assistant.drivers.anthropic_api import AnthropicDriver

    def fail(**kwargs):
        raise error
    return AnthropicDriver(NS(messages=NS(stream=fail)))


def _assert_logged_failure(caplog, driver, user, expected_code="provider_error"):
    with pytest.raises(DriverError) as result:
        async_to_sync(_run(driver, user))()
    assert result.value.code == expected_code
    records = [record for record in caplog.records if record.name == "django_core_micha.assistant.drivers.base"]
    assert len(records) == 1
    return records[0].getMessage()


def test_openai_provider_error_details_are_logged(caplog, user):
    error = ProviderFailure(400, {"message": "invalid schema", "type": "invalid_request_error",
                                  "code": "bad_schema", "param": "tools[0].parameters"})
    driver = _openai_driver(error)
    with caplog.at_level(logging.WARNING, logger="django_core_micha.assistant.drivers.base"):
        text = _assert_logged_failure(caplog, driver, user)
    assert all(value in text for value in ("400", "invalid_request_error", "bad_schema", "tools[0].parameters", "invalid schema"))


def test_anthropic_provider_error_details_are_logged(caplog, user):
    error = ProviderFailure(400, {"type": "error", "error": {"type": "invalid_request_error", "message": "invalid schema",
                                                                  "code": "bad_schema", "param": "tools"}})
    driver = _anthropic_driver(error)
    with caplog.at_level(logging.WARNING, logger="django_core_micha.assistant.drivers.base"):
        text = _assert_logged_failure(caplog, driver, user)
    assert all(value in text for value in ("400", "invalid_request_error", "bad_schema", "tools", "invalid schema"))


def test_provider_message_redacts_key_like_tokens(caplog, user):
    secret = "sk-proj-abcdefgh12345678"
    error = ProviderFailure(400, {"message": f"rejected token {secret}", "type": "invalid_request_error"})
    driver = _openai_driver(error)
    with caplog.at_level(logging.WARNING, logger="django_core_micha.assistant.drivers.base"):
        text = _assert_logged_failure(caplog, driver, user)
    assert secret not in text
    assert "[REDACTED]" in text


def test_api_429_still_maps_to_quota_exceeded(caplog, user):
    error = ProviderFailure(429, {"message": "rate limit", "type": "rate_limit_error", "code": "rate_limit"})
    driver = _openai_driver(error)
    with caplog.at_level(logging.WARNING, logger="django_core_micha.assistant.drivers.base"):
        text = _assert_logged_failure(caplog, driver, user, expected_code="quota_exceeded")
    assert "429" in text


def test_log_provider_error_extracts_fields_from_arbitrary_bodies_and_redacts_anthropic_keys(caplog):
    import logging
    from types import SimpleNamespace as NS

    from django_core_micha.assistant.drivers.base import log_provider_error

    openai_like = NS(status_code=422, body={"message": "bad value", "type": "invalid_request_error", "code": "bad_schema", "param": "tools[0]"})
    anthropic_like = NS(status_code=400, body={"type": "error", "error": {"type": "invalid_request_error", "message": "key sk-ant-api03-ABCDEFGH_12345678-xyz leaked"}})
    with caplog.at_level(logging.WARNING, logger="django_core_micha.assistant.drivers.base"):
        log_provider_error("openai_api", "m-1", openai_like)
        log_provider_error("anthropic_api", "m-2", anthropic_like)
        log_provider_error("openai_api", "m-3", ValueError("plain failure"))
    first, second, third = [record.getMessage() for record in caplog.records]
    assert "status=422" in first and "code=bad_schema" in first and "param=tools[0]" in first and "message=bad value" in first
    assert "model=m-2" in second and "status=400" in second and "sk-ant-api03" not in second and "[REDACTED]" in second
    assert "status=None" in third and "ValueError" in third and "plain failure" in third


def test_a_protected_failure_keeps_a_text_status_code_out_of_the_log(caplog):
    error = ProviderFailure("synthetic provider text", {"message": "synthetic message"})
    with caplog.at_level(logging.WARNING, logger="django_core_micha.assistant.drivers.base"):
        log_protected_provider_error("openai_api", error)
    assert caplog.messages == ["Protected assistant provider failed driver=openai_api status=None error=ProviderFailure"]


# The request body the real provider SDKs put on the wire, without network.


@pytest.fixture
def request_body_user(release):
    release(models=[OPENAI_MODEL, CLAUDE_MODEL])
    return get_user_model().objects.create_user(username="request-body-user", password="pw")


def _recording_driver(provider, bodies):
    """The real driver and SDK client; the transport records the body and refuses the request."""
    driver_type, client_type, http, _ = PROVIDERS[provider]

    def handle(request):
        bodies.append(json.loads(request.content))
        return http.Response(400, json={"type": "error", "error": {"type": "invalid_request_error", "message": "no"}})

    return driver_type(client_type(api_key="sk-test", http_client=http.AsyncClient(transport=http.MockTransport(handle))))


def _chat_call(driver, model, user, tools):
    async def consume():
        async for _ in driver.stream(model=model, user=user, messages=[{"role": "user", "content": "hello"}],
                                     system="system", tools=tools):
            pass

    with pytest.raises(DriverError, match="provider_error"):
        async_to_sync(consume)()


@pytest.mark.django_db
@pytest.mark.parametrize("provider", list(PROVIDERS))
def test_a_chat_call_sends_the_tools_field_only_with_tools(provider, request_body_user):
    bodies = []
    driver = _recording_driver(provider, bodies)
    model = PROVIDERS[provider][3]
    _chat_call(driver, model, request_body_user, [])
    _chat_call(driver, model, request_body_user,
               [ToolSpec("lookup", "Read records", "Read records", {}, lambda *_: None)])
    without, with_tool = bodies
    assert "tools" not in without
    assert [tool["name"] for tool in with_tool["tools"]] == ["lookup"]


@pytest.mark.django_db
@pytest.mark.parametrize("provider", list(PROVIDERS))
def test_a_completion_with_an_answer_schema_sends_no_tools_field(provider, request_body_user, monkeypatch):
    bodies = []
    driver = _recording_driver(provider, bodies)
    monkeypatch.setattr(completion, "_make_driver", lambda *_: driver)
    with pytest.raises(DriverError, match="provider_error"):
        async_to_sync(completion.acomplete)(request_body_user, prompt="question", model=PROVIDERS[provider][3],
                                            response_schema=SCHEMA)
    assert len(bodies) == 1
    assert "tools" not in bodies[0]
    assert "json_schema" in json.dumps(bodies[0])
