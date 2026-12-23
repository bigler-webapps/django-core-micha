"""Every provider request of a turn or a completion is bracketed by the ai_guard: reserve first, then settle or release.

The real drivers run over fake SDK clients built from real SDK types. One reference per request:
``chat-turn:<turn_id>:<n>`` for a turn and ``<reference>:<n>`` for a completion (n counts the requests from 1).
A request that reached the provider is settled (measured usage, or an estimate flagged ``usage_estimated``); a request
that did not is released. A guard denial reaches the user as its code and makes no provider call.
"""
from dataclasses import dataclass
from types import SimpleNamespace as NS

import pytest
from anthropic.types import Message, Usage
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings
from openai.types.responses import Response, ResponseCompletedEvent, ResponseTextDeltaEvent, ResponseUsage

from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant import completion, turns
from django_core_micha.assistant.drivers.anthropic_api import AnthropicDriver
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.drivers.openai_api import OpenAIDriver
from django_core_micha.assistant.hooks import ToolSpec
from django_core_micha.assistant.models import AssistantChat
from django_core_micha.billing.models import AICostRecord
from django_core_micha.ai_policy.tests.ai_config_support import SELLING, caps as group_caps

from .release_support import CLAUDE_MODEL, OPENAI_MODEL, release  # noqa: F401

pytestmark = pytest.mark.django_db

PROVIDERS = {"openai_api": (OpenAIDriver, OPENAI_MODEL), "anthropic_api": (AnthropicDriver, CLAUDE_MODEL)}
BOTH = pytest.mark.parametrize("provider", list(PROVIDERS))
# The price card of the release charges 2 USD micros per input token and 10 per output token.
INPUT_MICROS, OUTPUT_MICROS = 2, 10
UNKNOWN_COST = 20_000
SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"],
          "additionalProperties": False}
LOOKUP = ToolSpec("lookup", "Lookup", "Lookup", {}, lambda *_: ("tool text", []))
DENIALS = [
    pytest.param({"served": False}, "not_served", id="not-served"),
    pytest.param({"caps": group_caps(0, 0, 0)}, "monthly_cap_reached", id="monthly-cap"),
    pytest.param({"catalogue": SELLING}, "insufficient_tokens", id="insufficient-tokens"),
    pytest.param({"prices": {}}, "unpriced_route", id="unpriced-route"),
]


@dataclass
class Round:
    """One provider request: the text it streams, the tool it calls, the usage it reports, how it fails."""
    texts: tuple = ("answer",)
    usage: tuple = (11, 3)
    tool: str = ""
    failure: Exception | None = None


class Status(Exception):
    def __init__(self, status_code):
        super().__init__("provider failure")
        self.status_code = status_code


class Client:
    """A fake SDK client of either provider: request n plays ``rounds[n - 1]`` (the last round repeats)."""

    def __init__(self, *rounds):
        self.rounds = rounds or (Round(),)
        self.requests = []
        self.messages = NS(stream=self._anthropic_stream)
        self.responses = NS(create=self._openai_create)

    def _play(self, request):
        self.requests.append(request)
        return self.rounds[min(len(self.requests), len(self.rounds)) - 1], len(self.requests)

    def _anthropic_stream(self, **request):
        return _AnthropicStream(*self._play(request))

    async def _openai_create(self, **request):
        return _OpenAIEvents(*self._play(request))


class _AnthropicStream:
    def __init__(self, step, number):
        self.step, self.number = step, number

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    @property
    def text_stream(self):
        async def generate():
            for text in self.step.texts:
                yield text
            if self.step.failure is not None:
                raise self.step.failure
        return generate()

    async def get_final_message(self):
        tool = [NS(type="tool_use", id=f"tool-{self.number}", name=self.step.tool, input={})] if self.step.tool else []
        return Message.model_construct(id="msg_1", type="message", role="assistant", content=tool, model=CLAUDE_MODEL,
            stop_reason="tool_use" if tool else "end_turn", stop_sequence=None,
            usage=Usage.model_construct(input_tokens=self.step.usage[0], output_tokens=self.step.usage[1],
                                        cache_creation_input_tokens=0, cache_read_input_tokens=0))


class _OpenAIEvents:
    def __init__(self, step, number):
        self.step, self.number = step, number

    def __aiter__(self):
        async def events():
            for text in self.step.texts:
                yield ResponseTextDeltaEvent.model_construct(type="response.output_text.delta", delta=text)
            if self.step.tool:
                yield NS(type="response.output_item.added", item=NS(type="function_call", id=f"item-{self.number}",
                    call_id=f"call-{self.number}", name=self.step.tool, arguments="{}"))
            if self.step.failure is not None:
                raise self.step.failure
            yield ResponseCompletedEvent.model_construct(type="response.completed",
                response=Response.model_construct(usage=ResponseUsage.model_construct(
                    input_tokens=self.step.usage[0], output_tokens=self.step.usage[1], input_tokens_details=None),
                    output=[]))
        return events()


@pytest.fixture(autouse=True)
def _release(release):
    release(models=[OPENAI_MODEL, CLAUDE_MODEL])


@pytest.fixture
def user():
    return get_user_model().objects.create_user(username="bracketing-user", password="secret")


def _micros(usage):
    return usage[0] * INPUT_MICROS + usage[1] * OUTPUT_MICROS


def _rows():
    return list(AIGuardReservation.objects.order_by("reference"))


def _prepare_turn(monkeypatch, user, provider, client, tools=()):
    """A chat and a ``run`` callable for one turn on the real driver of ``provider`` over ``client``."""
    driver_class, model = PROVIDERS[provider]
    chat = AssistantChat.objects.create(owner=user, selected_driver=provider, selected_model=model,
                                        selected_effort="medium")
    monkeypatch.setattr(turns, "build_system_prompt", lambda _chat: "system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda _chat: list(tools))
    monkeypatch.setattr(turns, "_make_driver", lambda _name, _credential: driver_class(client))
    frames = []

    async def emit(frame):
        frames.append(frame)

    def run():
        return async_to_sync(turns.run_turn)(chat, user, "question", emit)
    return run, frames, chat


def _stream(provider, user, client, model=None, **options):
    driver_class, default_model = PROVIDERS[provider]
    driver = driver_class(client)

    async def run():
        return [event async for event in driver.stream(model=model or default_model,
                messages=[{"role": "user", "content": "hello"}], user=user, **options)]
    return async_to_sync(run)


def _complete(monkeypatch, user, provider, client, **options):
    driver_class, model = PROVIDERS[provider]
    monkeypatch.setattr(completion, "_make_driver", lambda _name, _credential: driver_class(client))
    return async_to_sync(completion.acomplete)(user, prompt="hello", model=model, **options)


@BOTH
def test_a_normal_turn_reserves_once_and_settles_the_measured_usage(provider, user, monkeypatch):
    client = Client()
    run, frames, _chat = _prepare_turn(monkeypatch, user, provider, client)
    turn = run()
    row = AIGuardReservation.objects.get()
    assert row.reference == f"chat-turn:{turn.pk}:1" and row.purpose == "chat" and row.model == PROVIDERS[provider][1]
    assert row.status == "settled" and row.usage_estimated is False
    assert (row.usage["input_tokens"], row.usage["output_tokens"]) == (11, 3)
    assert row.settled_micros == _micros((11, 3))
    record = AICostRecord.objects.get(user=user)
    assert record.reference == row.reference and (record.input_tokens, record.output_tokens) == (11, 3)
    assert len(client.requests) == 1 and turn.state == "completed"
    assert frames[-1]["type"] == "turn" and frames[-1]["turn"]["error_code"] is None


@BOTH
def test_a_turn_with_a_tool_round_reserves_and_settles_every_request(provider, user, monkeypatch):
    client = Client(Round(texts=(), usage=(11, 3), tool="lookup"), Round(texts=("done",), usage=(7, 2)))
    run, frames, _chat = _prepare_turn(monkeypatch, user, provider, client, tools=[LOOKUP])
    turn = run()
    first, second = _rows()
    assert (first.reference, second.reference) == (f"chat-turn:{turn.pk}:1", f"chat-turn:{turn.pk}:2")
    assert (first.status, second.status) == ("settled", "settled")
    assert [(row.usage["input_tokens"], row.usage["output_tokens"]) for row in (first, second)] == [(11, 3), (7, 2)]
    assert [row.settled_micros for row in (first, second)] == [_micros((11, 3)), _micros((7, 2))]
    assert [record.reference for record in AICostRecord.objects.filter(user=user).order_by("reference")] == [
        first.reference, second.reference]
    assert len(client.requests) == 2 and turn.assistant_text == "done"
    assert (turn.usage["input_tokens"], turn.usage["output_tokens"]) == (18, 5)
    assert [frame["phase"] for frame in frames if frame["type"] == "tool"] == ["start", "end"]


@BOTH
def test_a_provider_rejection_releases_the_reservation_and_records_no_cost(provider, user, monkeypatch):
    client = Client(Round(texts=(), failure=Status(400)))
    run, frames, _chat = _prepare_turn(monkeypatch, user, provider, client)
    with pytest.raises(DriverError) as error:
        run()
    assert error.value.code == "provider_error" and frames[-1]["turn"]["error_code"] == "provider_error"
    row = AIGuardReservation.objects.get()
    assert row.status == "released" and row.release_reason == "provider_rejected" and row.settled_micros == 0
    assert not AICostRecord.objects.filter(user=user).exists()


@BOTH
def test_a_failure_before_the_request_is_sent_releases_the_reservation(provider, user):
    client = Client()

    async def denied():
        return False
    with pytest.raises(DriverError) as error:
        _stream(provider, user, client, authorize=denied)()
    assert error.value.code == "access_lost" and client.requests == []
    row = AIGuardReservation.objects.get()
    assert row.status == "released" and row.release_reason == "not_sent"
    assert not AICostRecord.objects.filter(user=user).exists()


@BOTH
def test_an_interrupted_stream_settles_an_estimate_flagged_as_such(provider, user, monkeypatch):
    client = Client(Round(texts=("partial",), failure=RuntimeError("stream broke")))
    run, frames, _chat = _prepare_turn(monkeypatch, user, provider, client)
    with override_settings(DCM_ASSISTANT_UNKNOWN_TURN_COST_USD_MICROS=UNKNOWN_COST):
        with pytest.raises(DriverError) as error:
            run()
    assert error.value.code == "provider_error" and frames[-1]["turn"]["assistant_text"] == "partial"
    row = AIGuardReservation.objects.get()
    assert row.status == "settled" and row.usage_estimated is True
    assert row.usage["output_tokens"] == UNKNOWN_COST // OUTPUT_MICROS
    assert row.settled_micros == row.usage["input_tokens"] * INPUT_MICROS + UNKNOWN_COST
    assert AICostRecord.objects.filter(user=user, reference=row.reference).count() == 1


@BOTH
@pytest.mark.parametrize("options,code", DENIALS)
def test_a_guard_denial_reaches_the_user_and_makes_no_provider_call(provider, options, code, user, release,
                                                                    monkeypatch, settings):
    settings.DCM_AI_PAID = code == "insufficient_tokens"
    release(models=[OPENAI_MODEL, CLAUDE_MODEL], **options)
    client = Client()
    run, frames, _chat = _prepare_turn(monkeypatch, user, provider, client)
    with pytest.raises(DriverError) as error:
        run()
    assert error.value.code == code and client.requests == []
    assert frames[-1]["type"] == "turn" and frames[-1]["turn"]["state"] == "failed"
    assert frames[-1]["turn"]["error_code"] == code
    assert not AIGuardReservation.objects.exists() and not AICostRecord.objects.exists()


@BOTH
def test_an_unreleased_model_is_denied_at_the_request(provider, user):
    client = Client()
    with pytest.raises(DriverError) as error:
        _stream(provider, user, client, model="gpt-6-luna")()
    assert error.value.code == "model_not_released" and client.requests == []
    assert not AIGuardReservation.objects.exists()


@BOTH
def test_a_completion_reserves_every_request_under_a_numbered_reference(provider, user, monkeypatch):
    client = Client(Round(texts=('{"answer": 3}',), usage=(11, 3)), Round(texts=('{"answer": "ok"}',), usage=(7, 2)))
    result = _complete(monkeypatch, user, provider, client, response_schema=SCHEMA, reference="summary:4:9",
                       purpose="summary")
    assert result.data == {"answer": "ok"} and result.usage_reported is True
    assert (result.usage["input_tokens"], result.usage["output_tokens"]) == (18, 5)
    first, second = _rows()
    assert (first.reference, second.reference) == ("summary:4:9:1", "summary:4:9:2")
    assert (first.purpose, second.purpose, first.status, second.status) == ("summary", "summary", "settled", "settled")
    assert [(row.usage["input_tokens"], row.usage["output_tokens"]) for row in (first, second)] == [(11, 3), (7, 2)]
    assert AICostRecord.objects.filter(user=user, purpose="summary").count() == 2
    assert len(client.requests) == 2


@BOTH
def test_a_completion_without_a_reference_gets_a_generated_numbered_one(provider, user, monkeypatch):
    _complete(monkeypatch, user, provider, Client())
    row = AIGuardReservation.objects.get()
    assert row.reference.startswith("completion:") and row.reference.endswith(":1") and row.purpose == "completion"
    assert row.status == "settled" and row.usage_estimated is False


@BOTH
def test_a_rejected_completion_request_releases_its_reservation(provider, user, monkeypatch):
    client = Client(Round(texts=(), failure=Status(400)))
    with pytest.raises(DriverError) as error:
        _complete(monkeypatch, user, provider, client, reference="summary:1:1")
    assert error.value.code == "provider_error"
    row = AIGuardReservation.objects.get()
    assert row.reference == "summary:1:1:1" and row.status == "released"
    assert not AICostRecord.objects.filter(user=user).exists()


@BOTH
@pytest.mark.parametrize("options,code", DENIALS)
def test_a_completion_denial_makes_no_provider_call(provider, options, code, user, release, monkeypatch, settings):
    settings.DCM_AI_PAID = code == "insufficient_tokens"
    release(models=[OPENAI_MODEL, CLAUDE_MODEL], **options)
    client = Client()
    with pytest.raises(DriverError) as error:
        _complete(monkeypatch, user, provider, client)
    assert error.value.code == code and client.requests == []
    assert not AIGuardReservation.objects.exists() and not AICostRecord.objects.exists()


@BOTH
def test_a_reservation_that_fails_unexpectedly_sends_no_request(provider, user, monkeypatch):
    from django_core_micha.ai_policy import ai_guard

    def broken(*_args, **_kwargs):
        raise RuntimeError("database unavailable")
    monkeypatch.setattr(ai_guard, "reserve", broken)
    client = Client()
    with pytest.raises(DriverError) as error:
        _stream(provider, user, client)()
    assert error.value.code == "accounting_unavailable" and client.requests == []
    assert not AIGuardReservation.objects.exists() and not AICostRecord.objects.exists()


@BOTH
def test_a_settlement_that_fails_once_is_followed_by_one_estimate_never_two_charges(provider, user, monkeypatch):
    from django_core_micha.ai_policy import ai_guard

    real, failures = ai_guard.settle, []

    def flaky(*args, **kwargs):
        if not failures:
            failures.append(1)
            raise RuntimeError("database unavailable")
        return real(*args, **kwargs)
    monkeypatch.setattr(ai_guard, "settle", flaky)
    client = Client()
    with pytest.raises(DriverError) as error:
        _stream(provider, user, client)()
    assert error.value.code == "accounting_unavailable" and len(client.requests) == 1
    row = AIGuardReservation.objects.get()
    assert row.status == "settled" and row.usage_estimated is True
    assert AICostRecord.objects.filter(user=user, reference=row.reference).count() == 1


def test_an_interrupted_turn_settles_the_request_it_still_holds(user):
    from django_core_micha.ai_policy import ai_guard
    from django_core_micha.assistant.models import AssistantTurn
    from django_core_micha.assistant.turns import reconcile_interrupted

    chat = AssistantChat.objects.create(owner=user, selected_driver="openai_api", selected_model=OPENAI_MODEL,
                                        selected_effort="medium")
    turn = AssistantTurn.objects.create(chat=chat, sequence=1, user_text="q", driver="openai_api",
                                        model=OPENAI_MODEL, state="generating")
    ai_guard.reserve(user, reference=f"chat-turn:{turn.pk}:1", purpose="chat", model=OPENAI_MODEL,
                     max_input_tokens=1000, max_output_tokens=1000)
    assert AIGuardReservation.objects.get().status == "reserved"
    assert reconcile_interrupted(everything=True) == 1
    turn.refresh_from_db()
    row = AIGuardReservation.objects.get()
    assert turn.state == "interrupted"
    assert row.status == "settled" and row.usage_estimated is True
    assert AICostRecord.objects.filter(user=user, reference=row.reference).count() == 1


@BOTH
def test_a_reference_the_guard_already_settled_makes_no_second_provider_call(provider, user, monkeypatch):
    client = Client()
    _complete(monkeypatch, user, provider, client, reference="summary:7:7")
    assert len(client.requests) == 1
    with pytest.raises(DriverError) as error:
        _complete(monkeypatch, user, provider, client, reference="summary:7:7")
    assert error.value.code == "accounting_unavailable" and len(client.requests) == 1
    assert AICostRecord.objects.filter(user=user).count() == 1
