"""What a provider request costs when its turn is interrupted, for both API drivers.

Every request is reserved on the guard first. It is then settled with the usage the provider reported, settled with
an estimate once it left the process and no usage came back, or released when nothing reached the provider.
"""
import asyncio
from types import SimpleNamespace as NS

import pytest
from anthropic.types import Message, Usage
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings
from openai.types.responses import Response, ResponseCompletedEvent, ResponseTextDeltaEvent, ResponseUsage

from django_core_micha.ai_policy.models import AIGuardReservation, AIUsageCapLedger
from django_core_micha.assistant.drivers.anthropic_api import AnthropicDriver
from django_core_micha.assistant.drivers.base import DEFAULT_MAX_OUTPUT_TOKENS, DriverError
from django_core_micha.assistant.drivers.openai_api import OpenAIDriver
from django_core_micha.assistant.tests.release_support import CLAUDE_MODEL, OPENAI_MODEL, release  # noqa: F401
from django_core_micha.billing.models import AICostRecord
from django_core_micha.ai_policy.tests.ai_config_support import caps as group_caps

pytestmark = pytest.mark.django_db

PROVIDERS = {"anthropic_api": (AnthropicDriver, CLAUDE_MODEL), "openai_api": (OpenAIDriver, OPENAI_MODEL)}
BOTH = pytest.mark.parametrize("provider", list(PROVIDERS))
MESSAGES = [{"role": "user", "content": "hello"}]
# The price card of the release charges 2 USD micros per input token and 10 per output token.
INPUT_MICROS, OUTPUT_MICROS = 2, 10
REPORTED = (11, 3)
UNKNOWN_COST = 20_000


class Status(Exception):
    def __init__(self, status_code):
        super().__init__("provider failure")
        self.status_code = status_code


class Client:
    """A fake SDK client of either provider: it streams ``texts``, then hangs, fails or completes with ``REPORTED``."""

    def __init__(self, *, texts=("partial",), failure=None, hang=False):
        self.texts, self.failure, self.hang = texts, failure, hang
        self.requests = []
        self.messages = NS(stream=self._anthropic_stream)
        self.responses = NS(create=self._openai_create)

    async def end(self):
        if self.hang:
            await asyncio.Event().wait()
        if self.failure is not None:
            raise self.failure

    def _anthropic_stream(self, **kwargs):
        self.requests.append(kwargs)
        return _AnthropicStream(self)

    async def _openai_create(self, **kwargs):
        self.requests.append(kwargs)
        return _OpenAIEvents(self)


class _AnthropicStream:
    def __init__(self, client):
        self.client = client

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    @property
    def text_stream(self):
        async def generate():
            for text in self.client.texts:
                yield text
            await self.client.end()
        return generate()

    async def get_final_message(self):
        return Message.model_construct(id="msg_1", type="message", role="assistant", content=[], model=CLAUDE_MODEL,
            stop_reason="end_turn", stop_sequence=None,
            usage=Usage.model_construct(input_tokens=REPORTED[0], output_tokens=REPORTED[1],
                                        cache_creation_input_tokens=0, cache_read_input_tokens=0))


class _OpenAIEvents:
    def __init__(self, client):
        self.client = client

    def __aiter__(self):
        async def events():
            for text in self.client.texts:
                yield ResponseTextDeltaEvent.model_construct(type="response.output_text.delta", delta=text)
            await self.client.end()
            yield ResponseCompletedEvent.model_construct(type="response.completed",
                response=Response.model_construct(usage=ResponseUsage.model_construct(
                    input_tokens=REPORTED[0], output_tokens=REPORTED[1], input_tokens_details=None), output=[]))
        return events()


@pytest.fixture(autouse=True)
def _release(release):
    release(models=[OPENAI_MODEL, CLAUDE_MODEL])


@pytest.fixture
def user():
    return get_user_model().objects.create_user(username="aborted-cost-user", password="secret")


def _run(provider, user, client, **options):
    driver_class, model = PROVIDERS[provider]
    driver = driver_class(client)

    async def run():
        return [event async for event in driver.stream(model=model, messages=MESSAGES, user=user, **options)]
    return async_to_sync(run)


def _close_after_first_delta(provider, user, client):
    driver_class, model = PROVIDERS[provider]
    driver = driver_class(client)

    async def run():
        events = driver.stream(model=model, messages=MESSAGES, user=user)
        assert (await events.__anext__())["type"] == "delta"
        await events.aclose()
    return async_to_sync(run)


def _assert_estimated(user):
    """The one reservation was settled with the estimate of an unknown turn cost, and the cap ledger holds nothing."""
    row = AIGuardReservation.objects.get()
    assert row.status == "settled" and row.usage_estimated is True
    # The estimate charges the configured unknown-turn cost as output tokens at the price card's rate.
    assert row.usage["output_tokens"] == UNKNOWN_COST // OUTPUT_MICROS
    assert row.settled_micros == row.usage["input_tokens"] * INPUT_MICROS + UNKNOWN_COST
    ledger = AIUsageCapLedger.objects.get(user=user)
    assert ledger.reserved_micros == 0 and ledger.settled_micros == row.settled_micros
    return row


@BOTH
def test_completed_request_settles_the_reported_usage(provider, user):
    events = _run(provider, user, Client(texts=("answer",)))()
    usage = [event for event in events if event["type"] == "usage"]
    assert len(usage) == 1 and usage[0]["usage"]["input_tokens"] == REPORTED[0]
    row = AIGuardReservation.objects.get()
    assert row.status == "settled" and row.usage_estimated is False
    assert (row.usage["input_tokens"], row.usage["output_tokens"]) == REPORTED
    assert row.settled_micros == REPORTED[0] * INPUT_MICROS + REPORTED[1] * OUTPUT_MICROS
    assert row.reference.startswith("call:") and row.reference.endswith(":1")
    assert AICostRecord.objects.filter(user=user).count() == 1
    ledger = AIUsageCapLedger.objects.get(user=user)
    assert ledger.reserved_micros == 0 and ledger.settled_micros == row.settled_micros


def test_anthropic_reservation_tracks_the_requested_maximum_output(user):
    client = Client(texts=())
    _run("anthropic_api", user, client, max_tokens=100)()
    _run("anthropic_api", user, client, max_tokens=8192)()
    small, large = AIGuardReservation.objects.order_by("reserved_micros")
    assert [request["max_tokens"] for request in client.requests] == [100, 8192]
    assert 100 * OUTPUT_MICROS <= small.reserved_micros < 100 * OUTPUT_MICROS + 100
    assert large.reserved_micros >= 8192 * OUTPUT_MICROS
    assert small.status == large.status == "settled"


def test_openai_reserves_the_default_maximum_output(user):
    client = Client(texts=())
    _run("openai_api", user, client)()
    row = AIGuardReservation.objects.get()
    assert row.reserved_micros >= DEFAULT_MAX_OUTPUT_TOKENS * OUTPUT_MICROS
    assert "max_output_tokens" not in client.requests[0]


@BOTH
def test_cancelled_after_a_delta_settles_an_estimate(provider, user):
    driver_class, model = PROVIDERS[provider]
    driver = driver_class(Client(hang=True))

    async def run():
        started = asyncio.Event()

        async def consume():
            async for _event in driver.stream(model=model, messages=MESSAGES, user=user):
                started.set()
        task = asyncio.create_task(consume())
        await asyncio.wait_for(started.wait(), 5)
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    with override_settings(DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS=UNKNOWN_COST):
        async_to_sync(run)()
    _assert_estimated(user)


@BOTH
def test_generator_close_after_the_request_was_sent_settles_an_estimate(provider, user):
    with override_settings(DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS=UNKNOWN_COST):
        _close_after_first_delta(provider, user, Client())()
    _assert_estimated(user)


FAILURES = [
    pytest.param(lambda: RuntimeError("stream broke"), "provider_error", id="stream-error"),
    pytest.param(lambda: Status(500), "provider_error", id="server-error"),
    pytest.param(lambda: Status(429), "quota_exceeded", id="rate-limit"),
    pytest.param(lambda: asyncio.TimeoutError("timed out"), "provider_error", id="timeout"),
    pytest.param(lambda: ConnectionError("disconnected"), "provider_error", id="connection-lost"),
]


@BOTH
@pytest.mark.parametrize("make_failure,code", FAILURES)
def test_failure_after_the_request_was_sent_settles_an_estimate_and_keeps_the_original(
        provider, make_failure, code, user):
    failure = make_failure()
    with override_settings(DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS=UNKNOWN_COST):
        with pytest.raises(DriverError) as error:
            _run(provider, user, Client(failure=failure))()
    assert error.value.code == code and error.value.__cause__ is failure
    _assert_estimated(user)


@BOTH
def test_provider_rejection_releases_the_reservation(provider, user):
    failure = Status(400)
    with pytest.raises(DriverError) as error:
        _run(provider, user, Client(texts=(), failure=failure))()
    assert error.value.code == "provider_error" and error.value.__cause__ is failure
    row = AIGuardReservation.objects.get()
    assert row.status == "released" and row.release_reason == "provider_rejected"
    assert row.usage_estimated is False and row.settled_micros == 0
    ledger = AIUsageCapLedger.objects.get(user=user)
    assert ledger.reserved_micros == 0 and ledger.settled_micros == 0
    assert not AICostRecord.objects.filter(user=user).exists()


@BOTH
def test_failure_before_the_request_is_sent_releases_the_reservation(provider, user):
    client = Client()

    async def denied():
        return False
    with pytest.raises(DriverError) as error:
        _run(provider, user, client, authorize=denied)()
    assert error.value.code == "access_lost" and client.requests == []
    row = AIGuardReservation.objects.get()
    assert row.status == "released" and row.release_reason == "not_sent"
    assert not AICostRecord.objects.filter(user=user).exists()


@BOTH
def test_cap_refusal_before_the_provider_call_is_free(provider, user, release):
    release(models=[OPENAI_MODEL, CLAUDE_MODEL], caps=group_caps(0, 0, 0))
    client = Client()
    with pytest.raises(DriverError) as error:
        _run(provider, user, client)()
    assert error.value.code == "monthly_cap_reached" and client.requests == []
    assert not AIGuardReservation.objects.exists()
    assert not AICostRecord.objects.filter(user=user).exists()


@BOTH
def test_an_aborted_request_counts_against_the_cap_of_the_next_call(provider, user, release):
    # The cap covers one worst-case request (about 82,000 micros) but not a second one after an estimate of 50,000.
    release(models=[OPENAI_MODEL, CLAUDE_MODEL], caps=group_caps(0.1, 0.1, 0.1))
    with override_settings(DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS=50_000):
        _close_after_first_delta(provider, user, Client())()
    next_client = Client()
    with pytest.raises(DriverError) as error:
        _run(provider, user, next_client)()
    assert error.value.code == "monthly_cap_reached" and next_client.requests == []
    row = AIGuardReservation.objects.get()
    assert row.status == "settled" and row.usage_estimated is True and row.settled_micros >= 50_000
    ledger = AIUsageCapLedger.objects.get(user=user)
    assert ledger.reserved_micros == 0 and ledger.settled_micros == row.settled_micros
