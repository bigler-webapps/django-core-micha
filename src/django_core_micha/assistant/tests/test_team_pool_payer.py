"""Turns, titles, summaries and completions reserve with their project, so that its team pool pays them.

The project of a chat comes from ``DCM_ASSISTANT_BILLING_PROJECT``; a completion takes it as ``team``.
"""
import pytest
from asgiref.sync import async_to_sync
from django.test import override_settings

from django_core_micha.ai_policy import ai_guard
from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant import completion, title, turns
from django_core_micha.assistant.drivers import claude_cli
from django_core_micha.assistant.drivers.base import DriverError, RequestCounter, open_call
from django_core_micha.assistant.drivers.claude_cli import ClaudeCliDriver
from django_core_micha.assistant.hooks import AfterTurnResult
from django_core_micha.assistant.models import AssistantChat, AssistantSummary, AssistantTurn
from django_core_micha.billing.services import debit_tokens, grant_tokens, token_balance
from django_core_micha.billing.team_service import bind
from django_core_micha.billing.tests.purchase_support import TEAM_CATALOGUE, setup_central
from django_core_micha.billing.tests.team_support import join, paid_team, person

from .release_support import CLAUDE_MODEL, OPENAI_MODEL, model_row, release  # noqa: F401
from .subscription_support import FakeCli
from .test_turn_guard_bracketing import (BOTH, LOOKUP, PROVIDERS, SCHEMA, Client, Round, Status, _complete,
                                         _prepare_turn)

pytestmark = pytest.mark.django_db

PROJECT = "project-1"
PAYERS = pytest.mark.parametrize("case,mode,fallback", [
    ("member", "pool", False), ("short_pool", "tokens", True), ("outsider", "tokens", False)])


@pytest.fixture
def team(monkeypatch, settings, tmp_path, release):
    central = setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)
    release(models=[model_row(OPENAI_MODEL, tier="schnell"), model_row(CLAUDE_MODEL, tier="schnell")],
            catalogue=TEAM_CATALOGUE)
    team = paid_team(central, person("payer"))
    bind(team, team.payer, PROJECT)
    return team


def _funded(name):
    user = person(name)
    grant_tokens(user, 1000, reference=f"own-{name}", purpose="test")
    return user


@pytest.fixture
def member(team):
    user = _funded("member")
    join(team, user)
    return user


def _caller(case, team, member):
    if case == "short_pool":
        debit_tokens(team, token_balance(team), purpose="use", reference="drain")
    return _funded("outsider") if case == "outsider" else member


def _payments():
    return [(row.mode, row.pool_team_id, row.pool_fallback) for row in AIGuardReservation.objects.order_by("reference")]


def _chat_project(settings):
    settings.DCM_ASSISTANT_BILLING_PROJECT = lambda _user, _chat: PROJECT


@BOTH
def test_the_pool_pays_every_request_of_a_turn_with_a_tool_round_and_a_repair(provider, team, member, monkeypatch,
                                                                              settings):
    asked = []
    settings.DCM_ASSISTANT_BILLING_PROJECT = lambda user, chat: asked.append((user.pk, chat.pk)) or PROJECT
    settings.DCM_ASSISTANT_AFTER_TURN = (
        lambda _chat, _user, _turn, text: AfterTurnResult(repair="Again") if text == "first" else None)
    client = Client(Round(texts=(), tool="lookup"), Round(texts=("first",)), Round(texts=("done",)))
    run, frames, chat = _prepare_turn(monkeypatch, member, provider, client, tools=[LOOKUP])
    turn = run()
    assert turn.assistant_text == "done" and len(client.requests) == 3
    assert _payments() == [("pool", team.pk, False)] * 3
    assert token_balance(team) < 1000 and token_balance(member) == 1000
    assert frames[-1]["turn"]["pool_fallback"] is False
    assert asked == [(member.pk, chat.pk)]


@BOTH
@PAYERS
def test_the_turn_json_says_whether_own_tokens_paid_for_a_short_pool(provider, case, mode, fallback, team, member,
                                                                     monkeypatch, settings):
    _chat_project(settings)
    user = _caller(case, team, member)
    run, frames, _ = _prepare_turn(monkeypatch, user, provider, Client())
    run()
    assert _payments() == [(mode, team.pk if mode == "pool" else None, fallback)]
    assert frames[-1]["turn"]["pool_fallback"] is fallback


@BOTH
def test_the_pool_pays_the_summary_of_a_turn(provider, team, member, monkeypatch, settings):
    _chat_project(settings)
    client = Client()
    run, _frames, chat = _prepare_turn(monkeypatch, member, provider, client)
    monkeypatch.setattr(completion, "_make_driver", lambda *_: PROVIDERS[provider][0](client))
    for sequence in (1, 2, 3):
        AssistantTurn.objects.create(chat=chat, sequence=sequence, user_text="u", assistant_text="a",
                                     state="completed", context_tokens=50000)
    with override_settings(DCM_ASSISTANT_LIMITS={"context_limit_tokens": 10, "summary_keep_turns": 2}):
        run()
    assert sorted(AIGuardReservation.objects.values_list("purpose", "mode", "pool_team_id")) == [
        ("chat", "pool", team.pk), ("summary", "pool", team.pk)]


def _title_of_a_first_turn(provider, user, client, monkeypatch):
    driver_class, model = PROVIDERS[provider]
    return _title_on(provider, model, driver_class(client), user, monkeypatch)


def _title_on(provider, model, driver, user, monkeypatch):
    chat = AssistantChat.objects.create(owner=user, title="Question", selected_driver=provider, selected_model=model,
                                        selected_effort="medium")
    turn = AssistantTurn.objects.create(chat=chat, sequence=1, user_text="Question", assistant_text="Answer",
                                        state="completed", driver=provider, model=model)
    monkeypatch.setattr(completion, "_make_driver", lambda *_: driver)
    return async_to_sync(title.generate_title)(turn, user, "Question")


@BOTH
def test_the_pool_pays_the_title_of_a_chat(provider, team, member, monkeypatch, settings):
    _chat_project(settings)
    assert _title_of_a_first_turn(provider, member, Client(), monkeypatch).title == "answer"
    assert list(AIGuardReservation.objects.values_list("purpose", "mode", "pool_team_id")) == [
        ("title", "pool", team.pk)]


@BOTH
@PAYERS
def test_a_completion_and_its_repair_reserve_with_the_project(provider, case, mode, fallback, team, member,
                                                              monkeypatch):
    user = _caller(case, team, member)
    client = Client(Round(texts=('{"answer": 3}',)), Round(texts=('{"answer": "ok"}',)))
    result = _complete(monkeypatch, user, provider, client, response_schema=SCHEMA, team=PROJECT)
    assert _payments() == [(mode, team.pk if mode == "pool" else None, fallback)] * 2
    assert result.pool_fallback is fallback


def test_the_subscription_driver_reserves_with_the_project(team, member, monkeypatch):
    async def run_cli(_self, *, call, **_run):
        call.sent = True
        yield {"type": "usage", "usage": {"input_tokens": 11, "output_tokens": 3}}
    monkeypatch.setattr(ClaudeCliDriver, "_run", run_cli)

    async def run():
        return [event async for event in ClaudeCliDriver().stream(prompt="{}", model=CLAUDE_MODEL, user=member,
                                                                  billing_requests=RequestCounter(PROJECT))]
    async_to_sync(run)()
    assert _payments() == [("pool", team.pk, False)]
    assert AIGuardReservation.objects.get().status == "settled"


@pytest.fixture
def subscription_reserves(team, member, release, settings, monkeypatch, tmp_path):
    """Open the subscription route to the member as a superuser; returns the arguments of every reservation."""
    release(models=[model_row(OPENAI_MODEL, tier="schnell"), model_row(CLAUDE_MODEL, tier="schnell")],
            catalogue=TEAM_CATALOGUE, operator_subscription=True)
    type(member).objects.filter(pk=member.pk).update(is_superuser=True)
    member.is_superuser = True
    settings.DCM_ASSISTANT_CLI_ROOT = str(tmp_path / "cli")
    monkeypatch.setattr(claude_cli, "_supports_json_schema", lambda _binary: False)
    _chat_project(settings)
    real, calls = ai_guard.reserve, []
    monkeypatch.setattr(ai_guard, "reserve", lambda user, **options: calls.append(options) or real(user, **options))
    return calls


def _purposes_and_projects(calls):
    return [(options["purpose"], options["team"]) for options in calls]


def _subscription_chat(user):
    return AssistantChat.objects.create(owner=user, selected_driver="claude_cli", selected_model=CLAUDE_MODEL,
                                        selected_effort="medium")


def _subscription_turn(monkeypatch, user, chat, fake):
    monkeypatch.setattr(turns, "build_system_prompt", lambda _chat: "system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda _chat: [])
    monkeypatch.setattr(turns, "_make_driver", lambda *_: fake.driver())

    async def emit(_frame):
        return None
    return async_to_sync(turns.run_turn)(chat, user, "question", emit)


def test_a_subscription_turn_and_its_repair_reserve_with_the_project(subscription_reserves, member, monkeypatch,
                                                                     settings):
    settings.DCM_ASSISTANT_AFTER_TURN = (
        lambda _chat, _user, _turn, text: AfterTurnResult(repair="Again") if text == "first" else None)
    fake = FakeCli(monkeypatch, answers=["first", "done"])
    turn = _subscription_turn(monkeypatch, member, _subscription_chat(member), fake)
    assert turn.assistant_text == "done" and fake.calls == 2
    assert _purposes_and_projects(subscription_reserves) == [("chat", PROJECT)] * 2


def test_a_subscription_completion_and_its_repair_reserve_with_the_project(subscription_reserves, member,
                                                                           monkeypatch):
    fake = FakeCli(monkeypatch, answers=['{"answer": 3}', '{"answer": "ok"}'])
    monkeypatch.setattr(completion, "_make_driver", lambda *_: fake.driver())
    result = async_to_sync(completion.acomplete)(member, prompt="hello", model=CLAUDE_MODEL,
                                                 response_schema=SCHEMA, team=PROJECT)
    assert result.data == {"answer": "ok"} and fake.calls == 2
    assert _purposes_and_projects(subscription_reserves) == [("completion", PROJECT)] * 2


def test_the_summary_of_a_subscription_turn_reserves_with_the_project(subscription_reserves, member, monkeypatch):
    chat = _subscription_chat(member)
    for sequence in (1, 2, 3):
        AssistantTurn.objects.create(chat=chat, sequence=sequence, user_text="u", assistant_text="a",
                                     state="completed", context_tokens=50000)
    fake = FakeCli(monkeypatch, answers=["summary", "done"])
    monkeypatch.setattr(completion, "_make_driver", lambda *_: fake.driver())
    with override_settings(DCM_ASSISTANT_LIMITS={"context_limit_tokens": 10, "summary_keep_turns": 2}):
        _subscription_turn(monkeypatch, member, chat, fake)
    assert AssistantSummary.objects.get().text == "summary" and fake.calls == 2
    assert _purposes_and_projects(subscription_reserves) == [("summary", PROJECT), ("chat", PROJECT)]


def test_the_title_of_a_subscription_chat_reserves_with_the_project(subscription_reserves, member, monkeypatch):
    fake = FakeCli(monkeypatch)
    chat = _title_on("claude_cli", CLAUDE_MODEL, fake.driver(), member, monkeypatch)
    assert chat.title == "Synthetic answer" and fake.calls == 1
    assert _purposes_and_projects(subscription_reserves) == [("title", PROJECT)]


async def _fail_unsent(call):
    await call.abort(RuntimeError("no request"))


async def _reject(call):
    call.sent = True
    await call.abort(Status(400))


async def _report(call):
    call.sent = True
    await call.settle({"input_tokens": 11, "output_tokens": 3})


async def _break_off(call):
    call.sent = True
    await call.abort(RuntimeError("stream broke"))


@pytest.mark.parametrize("close,status", [
    (_fail_unsent, "released"), (_reject, "released"), (_report, "settled"), (_break_off, "settled")],
    ids=["not-sent", "rejected", "reported", "estimated"])
def test_only_a_settled_request_marks_a_pool_fallback(close, status, team, member):
    user = _caller("short_pool", team, member)
    requests = RequestCounter(PROJECT)

    async def run():
        call = await open_call(user, OPENAI_MODEL, reference="completion:flag", purpose="completion",
                               requests=requests, max_input_tokens=100, max_output_tokens=100)
        await close(call)
    async_to_sync(run)()
    row = AIGuardReservation.objects.get()
    assert row.pool_fallback is True and row.status == status
    assert requests.pool_fallback is (status == "settled")


@pytest.mark.parametrize("released", [False, True], ids=["held", "released"])
def test_an_interrupted_turn_reports_a_pool_fallback_unless_it_was_released(released, team, member):
    user = _caller("short_pool", team, member)
    chat = AssistantChat.objects.create(owner=user, selected_driver="openai_api", selected_model=OPENAI_MODEL,
                                        selected_effort="medium")
    turn = AssistantTurn.objects.create(chat=chat, sequence=1, user_text="q", driver="openai_api",
                                        model=OPENAI_MODEL, state="generating")
    reference = f"chat-turn:{turn.pk}:1"
    held = ai_guard.reserve(user, reference=reference, purpose="chat", model=OPENAI_MODEL,
                            max_input_tokens=100, max_output_tokens=100, team=PROJECT)
    assert held.pool_fallback is True
    if released:
        ai_guard.release(reference, reason="not_sent")
    assert turns.reconcile_interrupted(everything=True) == 1
    turn.refresh_from_db()
    payload = turns.turn_payload(turn)
    assert payload["state"] == "interrupted" and payload["usage"] is None
    assert payload["pool_fallback"] is (not released)


def _raising(_user, _chat):
    raise RuntimeError("project lookup failed")


@BOTH
@pytest.mark.parametrize("hook", [_raising, lambda _user, _chat: 7], ids=["raises", "wrong-type"])
def test_a_broken_hook_makes_no_provider_call(provider, hook, team, member, monkeypatch, settings):
    settings.DCM_ASSISTANT_BILLING_PROJECT = hook
    client = Client()
    run, frames, _ = _prepare_turn(monkeypatch, member, provider, client)
    with pytest.raises(DriverError) as error:
        run()
    assert error.value.code == "accounting_unavailable"
    assert frames[-1]["turn"]["error_code"] == "accounting_unavailable"
    assert _title_of_a_first_turn(provider, member, client, monkeypatch) is None
    assert client.requests == [] and not AIGuardReservation.objects.exists()


@BOTH
def test_without_a_hook_and_a_team_the_reservation_is_the_one_of_5_0_0(provider, team, member, monkeypatch):
    real, calls = ai_guard.reserve, []
    monkeypatch.setattr(ai_guard, "reserve", lambda user, **options: calls.append(options) or real(user, **options))
    run, frames, _ = _prepare_turn(monkeypatch, member, provider, Client())
    run()
    result = _complete(monkeypatch, member, provider, Client())
    assert len(calls) == 2 and _payments() == [("tokens", None, False)] * 2
    assert frames[-1]["turn"]["pool_fallback"] is False and result.pool_fallback is False
    for options in calls:
        assert options.pop("team") is None
        # A replay without the argument is accepted only when the request is the same as the stored one.
        assert real(member, **options).reference == options["reference"]
