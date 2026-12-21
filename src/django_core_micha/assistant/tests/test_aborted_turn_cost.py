"""What a provider request costs when its turn is interrupted: every request is reserved on the guard first, then
settled with the reported usage, settled with an estimate once it left the process and no usage came back, or
released when nothing reached the provider."""
import asyncio
from types import SimpleNamespace as NS

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant.drivers.anthropic_api import AnthropicDriver
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.models import AssistantChat, AssistantTurn

from .release_support import CLAUDE_MODEL, release  # noqa: F401

pytestmark = pytest.mark.django_db

# The price card of the release charges 10 USD micros per output token.
OUTPUT_MICROS_PER_TOKEN = 10
INPUT_MICROS_PER_TOKEN = 2


@pytest.fixture(autouse=True)
def _release(release):
    release(models=[CLAUDE_MODEL])


@pytest.fixture
def user():
    return get_user_model().objects.create_user(username="aborted-cost-user", password="secret")


class Stream:
    """An Anthropic message stream: it yields ``texts``, then fails, hangs or completes with usage 5 in, 1 out."""

    def __init__(self, texts=(), *, failure=None, hang=False):
        self.texts, self.failure, self.hang = texts, failure, hang

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    @property
    def text_stream(self):
        async def generate():
            for text in self.texts:
                yield text
            if self.hang:
                await asyncio.Event().wait()
            if self.failure is not None:
                raise self.failure
        return generate()

    async def get_final_message(self):
        return NS(content=[], usage=NS(input_tokens=5, output_tokens=1))


class ProviderStatus(Exception):
    def __init__(self, status_code):
        self.status_code = status_code
        super().__init__("provider failure")


def _driver(stream, requested=None):
    def open_stream(**kwargs):
        if requested is not None:
            requested.append(kwargs["max_tokens"])
        return stream
    return AnthropicDriver(NS(messages=NS(stream=open_stream)))


def _run(driver, user, **options):
    async def run():
        return [event async for event in driver.stream(model=CLAUDE_MODEL, messages=[{"role": "user", "content": "hi"}],
                                                       user=user, **options)]
    return async_to_sync(run)


def test_reservation_tracks_requested_max_tokens(user):
    requested = []
    driver = _driver(Stream(), requested)
    _run(driver, user, max_tokens=100)()
    _run(driver, user, max_tokens=8192)()
    first, second = AIGuardReservation.objects.order_by("pk")
    assert requested == [100, 8192]
    assert first.reserved_micros < second.reserved_micros
    assert first.status == second.status == "settled"


def test_completed_request_settles_the_reported_usage(user):
    _run(_driver(Stream(("answer",))), user)()
    row = AIGuardReservation.objects.get()
    assert row.status == "settled" and row.usage_estimated is False
    assert (row.usage["input_tokens"], row.usage["output_tokens"]) == (5, 1)
    assert row.settled_micros == 5 * INPUT_MICROS_PER_TOKEN + 1 * OUTPUT_MICROS_PER_TOKEN


@pytest.mark.parametrize("failure", [RuntimeError("stream broke"), ProviderStatus(500)])
def test_stream_interrupted_after_the_request_was_sent_settles_an_estimate(user, failure):
    with override_settings(DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS=20_000):
        with pytest.raises(DriverError) as error:
            _run(_driver(Stream(("partial",), failure=failure)), user)()
    assert error.value.code == "provider_error"
    row = AIGuardReservation.objects.get()
    assert row.status == "settled" and row.usage_estimated is True
    # The estimate charges the configured unknown-turn cost as output tokens at the price card's rate.
    assert row.usage["output_tokens"] == 20_000 // OUTPUT_MICROS_PER_TOKEN
    assert row.settled_micros == row.usage["input_tokens"] * INPUT_MICROS_PER_TOKEN + 20_000


def test_cancelled_after_the_request_was_sent_settles_an_estimate(user):
    driver = _driver(Stream(("partial",), hang=True))
    async def timed():
        return await asyncio.wait_for(_run_async(driver, user), 0.2)
    with pytest.raises(TimeoutError):
        async_to_sync(timed)()
    row = AIGuardReservation.objects.get()
    assert row.status == "settled" and row.usage_estimated is True


async def _run_async(driver, user):
    return [event async for event in driver.stream(model=CLAUDE_MODEL, messages=[], user=user)]


def test_provider_rejection_releases_the_reservation(user):
    with pytest.raises(DriverError):
        _run(_driver(Stream(failure=ProviderStatus(400))), user)()
    row = AIGuardReservation.objects.get()
    assert row.status == "released" and row.release_reason == "provider_rejected"
    assert row.usage_estimated is False and row.settled_micros == 0


def test_failure_before_the_request_is_sent_releases_the_reservation(user):
    requested = []
    async def denied():
        return False
    with pytest.raises(DriverError) as error:
        _run(_driver(Stream(), requested), user, authorize=denied)()
    assert error.value.code == "access_lost" and requested == []
    row = AIGuardReservation.objects.get()
    assert row.status == "released" and row.release_reason == "not_sent"


@pytest.mark.parametrize("fails", [False, True])
def test_turn_request_settles_under_the_turn_reference(monkeypatch, user, fails):
    from django_core_micha.assistant import turns
    chat = AssistantChat.objects.create(owner=user, selected_driver="anthropic_api", selected_model=CLAUDE_MODEL,
                                        selected_effort="medium")
    driver = _driver(Stream(("answer",), failure=RuntimeError("stream broke") if fails else None))
    monkeypatch.setattr(turns, "build_system_prompt", lambda *_: "system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [])
    monkeypatch.setattr(turns, "_make_driver", lambda *_: driver)
    async def emit(_frame):
        pass
    async def run():
        return await turns.run_turn(chat, user, "question", emit)
    if fails:
        with pytest.raises(DriverError):
            async_to_sync(run)()
    else:
        async_to_sync(run)()
    turn = AssistantTurn.objects.get(chat=chat)
    row = AIGuardReservation.objects.get(reference=f"chat-turn:{turn.pk}:1")
    assert turn.state == ("failed" if fails else "completed")
    assert row.status == "settled" and row.usage_estimated is fails
    if not fails:
        assert (row.usage["input_tokens"], row.usage["output_tokens"]) == (5, 1)
