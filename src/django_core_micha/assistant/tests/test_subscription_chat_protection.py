"""T2: chat on the Claude subscription route (claude_cli) under the modes contract, synthetic data only.

A fake CLI process records what it is given; no binary, credential, provider or real data is involved.
"""
import asyncio
import json
import logging
import os

import pytest
from asgiref.sync import async_to_sync

from django_core_micha.assistant import turns
from django_core_micha.assistant.disclosure import FieldSelection, ProtectedPayload
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import AfterTurnResult, ToolSpec
from django_core_micha.assistant.masking_detector import MaskingDetector
from django_core_micha.assistant.models import AssistantChat, AssistantSummary, AssistantTurn
from django_core_micha.assistant.tests.subscription_support import FakeCli, Switch, cli_ready, declare, store_state
from django_core_micha.assistant.tests.test_chat_field_selection import PRIVATE, selected  # noqa: F401
from django_core_micha.assistant.tests.test_chat_masking_modes import context_payload, spec
from django_core_micha.assistant.tests.test_protected_input import chat_setup, emit, protected_setup  # noqa: F401
from django_core_micha.billing.models import AICostRecord, AIReservation, AISettlement, TokenEntry

from .release_support import CLAUDE_MODEL, OPENAI_MODEL

pytestmark = pytest.mark.django_db
REFUSED = "protected_content_unavailable"


class Cli:
    def __init__(self, user, chat, fake, switch, calls, settings):
        self.user, self.chat, self.fake, self.switch, self.calls, self.settings = user, chat, fake, switch, calls, settings

    def declare(self, mode="standard", **kwargs):
        declare(self.settings, {"chat": cli_ready(mode, **kwargs)})

    def run(self, message="ordinary", emitter=emit):
        return async_to_sync(turns.run_turn)(self.chat, self.user, message, emitter)

    def body(self):
        return "".join(self.fake.requests).replace("\\", "")


@pytest.fixture
def cli(selected, settings, monkeypatch, tmp_path):  # noqa: F811
    (user, chat), _unused_provider, calls = selected
    store_state(settings)  # a claude and an openai model, the operator subscription switch on
    type(user).objects.filter(pk=user.pk).update(is_superuser=True)  # the route is open to a superuser
    user.is_superuser = True
    settings.DCM_ASSISTANT_CLI_ROOT = str(tmp_path)
    chat.selected_driver, chat.selected_model, chat.session_source_id = "claude_cli", CLAUDE_MODEL, "subscription"
    chat.save(update_fields=["selected_driver", "selected_model", "session_source_id"])
    fake = FakeCli(monkeypatch)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: fake.driver())
    harness = Cli(user, chat, fake, Switch(settings), calls, settings)
    harness.declare("standard")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date")
    return harness


def lookup_tool(handler, *, masking=()):
    return lambda *_: [ToolSpec("lookup", "Lookup", "Lookup", {}, handler, masking=masking)]


def tool_data(answer):
    content = answer["content"]
    return json.loads(content) if isinstance(content, str) else content


def no_wallet_entries():
    return not (TokenEntry.objects.exists() or AIReservation.objects.exists() or AISettlement.objects.exists())


# --- Standard and Context ----------------------------------------------------------------------------------

def test_standard_masks_the_selected_fields_and_keeps_the_rest(cli, monkeypatch):
    monkeypatch.setattr(turns, "build_turn_context", context_payload())
    row = cli.run(PRIVATE)
    assert cli.fake.calls == 1
    assert row.protected_input["text"] == "[MASKED]"
    assert "synthetic date" not in cli.fake.sent() and PRIVATE not in cli.body().split('"message"')[1][:40]
    # Standard never scans fields no rule selects: the detector sees only the mandatory free-text field.
    assert [text for text, _ in cli.calls] == [PRIVATE]
    assert f"note {PRIVATE}" in cli.body()
    assert no_wallet_entries()


def test_context_scans_every_string_of_message_and_context(cli, monkeypatch):
    cli.declare("context")
    cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    monkeypatch.setattr(turns, "build_turn_context", context_payload())
    cli.run(f"ask {PRIVATE}")
    assert cli.fake.calls == 1 and PRIVATE not in cli.fake.sent()
    # Context adds the message, the plain context and the unselected field; typed fields and keys never go.
    detected = "\n".join(text for text, _ in cli.calls)
    for expected in (f"ask {PRIVATE}", f"shell {PRIVATE}", f"note {PRIVATE}"):
        assert expected in detected
    assert "synthetic date" not in detected and "dob" not in detected and '"other"' not in detected


def test_context_exclusions_skip_only_additional_detection(cli, monkeypatch):
    cli.declare("context")
    cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None, exclude_message=True, exclude_context=(("raw",),))
    monkeypatch.setattr(turns, "build_turn_context", context_payload((("other",),)))
    cli.run(f"ask {PRIVATE}")
    body = cli.body()
    assert f"ask {PRIVATE}" in body and f"shell {PRIVATE}" in body and f"note {PRIVATE}" in body
    assert body.count(PRIVATE) == 3  # the mandatory selected field is masked although everything else is excluded


def test_routes_may_use_different_modes_on_one_workload(cli, monkeypatch):
    # Paid API routes stay in Standard while the subscription route runs Context.
    declare(cli.settings, {"chat": cli_ready("standard", routes=("openai_api", "claude_cli"),
                                              route_modes=(("claude_cli", "context"),))})
    cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    monkeypatch.setattr(turns, "build_turn_context", context_payload())
    cli.run(f"ask {PRIVATE}")
    assert PRIVATE not in cli.fake.sent() and cli.calls


# --- Ordinary turns on an explicitly declared route ----------------------------------------------------------

def test_an_ordinary_turn_runs_with_tools_and_replay_when_the_route_is_declared(cli, monkeypatch):
    # No protected input, no protected data: the route still needs its explicit declaration and evidence.
    # (Context needs a reviewed input declaration on every turn, so the ordinary case is Standard.)
    cli.declare("standard")
    cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    monkeypatch.setattr(turns, "tools_for_chat", lookup_tool(lambda *_: ({"plain": "ordinary text"}, [])))
    cli.fake.tool = ("lookup", {})
    first = cli.run("ordinary first question")
    assert first.assistant_text == "Synthetic answer" and cli.fake.calls == 1
    assert cli.fake.tool_answers[0]["status"] == "ok"
    cli.fake.tool = None
    cli.run("ordinary second question")
    history = json.loads(cli.fake.requests[1])["history"]
    assert history[0] == {"role": "user", "content": "ordinary first question"}


def test_an_undeclared_route_refuses_an_ordinary_turn_before_disclosure(cli):
    cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    cli.declare("standard", routes=("openai_api", "anthropic_api"))
    with pytest.raises(DriverError, match=REFUSED):
        cli.run("ordinary question")
    assert cli.fake.calls == 0 and not cli.fake.argv
    # The older contracts never routed ordinary CLI turns through capability resolution: unchanged.
    cli.settings.DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"
    cli.run("ordinary question")
    assert cli.fake.calls == 1


# --- Unavailable capability or evidence --------------------------------------------------------------------

@pytest.mark.parametrize("variant", ["switch_off", "not_a_superuser", "support_missing", "route_not_declared",
                                     "not_reviewed", "chat_off", "capability_missing"])
def test_unavailable_route_refuses_before_any_cli_call(cli, variant):
    before = AICostRecord.objects.count()
    if variant == "switch_off":
        # The claude model then runs on the paid route, which this declaration does not enable.
        cli.switch.off()
    elif variant == "not_a_superuser":
        type(cli.user).objects.filter(pk=cli.user.pk).update(is_superuser=False)
    elif variant == "support_missing":
        cli.declare("standard", support=0)
    elif variant == "route_not_declared":
        cli.declare("standard", routes=("openai_api",))
    elif variant == "not_reviewed":
        cli.declare("context", reviewed=False)
        cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    elif variant == "chat_off":
        declare(cli.settings, {"completion": cli_ready("standard")})
    else:
        cli.settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    with pytest.raises(DriverError, match=REFUSED):
        cli.run()
    assert cli.fake.calls == 0 and not cli.fake.argv
    assert AICostRecord.objects.count() == before and no_wallet_entries()


def test_a_missing_cli_runtime_makes_no_call_and_no_debit(cli, monkeypatch):
    from django_core_micha.assistant.drivers import claude_cli as module
    monkeypatch.setattr(module.shutil, "which", lambda _name: None)
    with pytest.raises(DriverError):
        cli.run()
    assert cli.fake.calls == 0 and no_wallet_entries()


def test_the_subscription_route_stays_refused_under_the_older_contract(cli):
    cli.settings.DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"
    with pytest.raises(DriverError, match=REFUSED):
        cli.run()
    assert cli.fake.calls == 0


def test_closing_the_route_between_turns_stops_the_next_turn(cli):
    cli.run("first")
    assert cli.fake.calls == 1
    cli.switch.off()
    with pytest.raises(DriverError, match=REFUSED):
        cli.run("second")
    assert cli.fake.calls == 1


# --- Bridge tool results -----------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["standard", "context"])
@pytest.mark.parametrize("as_text", [False, True])
def test_bridge_tool_result_gets_the_declared_minimum_protection(cli, monkeypatch, mode, as_text):
    cli.declare(mode)
    cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date" if mode == "standard" else None)
    content = {"dob": "synthetic date", "public": f"public {PRIVATE}"}
    selection = FieldSelection("test-source", content={("dob",): "birth_date"}, exclude_content=(("public",),))
    monkeypatch.setattr(turns, "tools_for_chat", lookup_tool(
        lambda *_: (json.dumps(content) if as_text else content, []), masking=(selection,)))
    cli.fake.tool = ("lookup", {})
    cli.run("ask")
    answer = cli.fake.tool_answers[0]
    assert answer["status"] == "ok"
    data = tool_data(answer)
    assert data["dob"] == "[MASKED]" and "synthetic date" not in cli.fake.sent()
    assert data["public"] == f"public {PRIVATE}"
    assert all("dob" not in text and "public" not in text for text, _ in cli.calls)


def test_context_mode_detects_free_text_in_a_bridge_result(cli, monkeypatch):
    cli.declare("context")
    cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    monkeypatch.setattr(turns, "tools_for_chat", lookup_tool(lambda *_: ({"plain": f"found {PRIVATE}"}, [])))
    cli.fake.tool = ("lookup", {})
    cli.run("ask")
    assert PRIVATE not in json.dumps(cli.fake.tool_answers) and PRIVATE not in cli.fake.sent()


def test_a_protected_payload_result_is_masked_before_the_bridge_answers(cli, monkeypatch):
    payload = ProtectedPayload("test-source", "tool", "v1", {"date": "synthetic date", "selected": PRIVATE})
    monkeypatch.setattr(turns, "tools_for_chat", lookup_tool(lambda *_: (payload, [])))
    cli.fake.tool = ("lookup", {})
    cli.run("ask")
    assert cli.fake.tool_answers[0]["status"] == "ok"
    assert "synthetic date" not in cli.fake.sent() and PRIVATE not in json.dumps(cli.fake.tool_answers)


def test_release_loss_inside_a_tool_withholds_its_result(cli, monkeypatch, protected_setup):  # noqa: F811
    def handler(*_):
        protected_setup["release_allowed"] = False
        return ProtectedPayload("test-source", "tool", "v1", {"date": "synthetic date"}), []
    monkeypatch.setattr(turns, "tools_for_chat", lookup_tool(handler))
    cli.fake.tool = ("lookup", {})
    with pytest.raises((DriverError, asyncio.CancelledError)):
        cli.run("ask")
    assert cli.fake.tool_answers[0]["status"] == "error"
    assert "synthetic date" not in cli.fake.sent()


def test_route_loss_inside_a_tool_withholds_its_result(cli, monkeypatch):
    def handler(*_):
        cli.switch.off()
        return {"plain": f"found {PRIVATE}"}, []
    monkeypatch.setattr(turns, "tools_for_chat", lookup_tool(handler))
    cli.fake.tool = ("lookup", {})
    with pytest.raises((DriverError, asyncio.CancelledError)):
        cli.run("ask")
    assert cli.fake.tool_answers[0]["status"] == "error"
    assert PRIVATE not in cli.fake.sent()


def test_a_lapse_before_transmission_sends_no_prompt(cli):
    cli.fake.on_start = cli.switch.off  # the route closes after the start-up steps, before the prompt is transmitted
    with pytest.raises((DriverError, asyncio.CancelledError)):
        cli.run("ask")
    assert cli.fake.requests == [] and cli.fake.calls == 0


def test_a_release_lost_before_transmission_sends_no_prompt(cli, protected_setup):  # noqa: F811
    cli.fake.on_start = lambda: protected_setup.update(release_allowed=False)
    with pytest.raises((DriverError, asyncio.CancelledError)):
        cli.run(PRIVATE)
    assert cli.fake.requests == []


def test_a_lapse_before_the_bridge_call_never_runs_the_tool(cli, monkeypatch):
    ran = []
    monkeypatch.setattr(turns, "tools_for_chat", lookup_tool(lambda *_: ran.append(1) or ({"plain": "x"}, [])))
    cli.fake.tool = ("lookup", {})
    cli.fake.after_prompt = cli.switch.off
    with pytest.raises((DriverError, asyncio.CancelledError)):
        cli.run("ask")
    assert ran == [] and cli.fake.tool_answers[0]["status"] == "error"


def test_an_answer_produced_after_the_route_closed_is_withheld(cli):
    cli.fake.after_prompt = cli.switch.off
    with pytest.raises((DriverError, asyncio.CancelledError)):
        cli.run("ask")
    assert not AssistantTurn.objects.filter(chat=cli.chat, state="completed").exists()


def test_history_is_bound_to_the_subscription_route_it_ran_under(cli):
    cli.run(PRIVATE)
    # Closed route, the paid route enabled: the same model now runs on the paid route and the history written
    # on the subscription route is not replayed to it.
    declare(cli.settings, {"chat": cli_ready("standard", routes=("openai_api", "anthropic_api", "claude_cli"))})
    cli.switch.off()
    frames = []

    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match=REFUSED):
        cli.run("follow-up", collect)
    assert cli.fake.calls == 1
    assert {"type": "notice", "code": "protected_history_unverified"} in frames
    cli.switch.on()
    cli.run("follow-up")  # the subscription route replays it
    assert cli.fake.calls == 2


def test_a_tool_for_another_source_is_withheld_from_the_cli(cli, monkeypatch):
    cli.declare("context")
    cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    other = FieldSelection("other-source", content={("dob",): "birth_date"})
    monkeypatch.setattr(turns, "tools_for_chat", lookup_tool(lambda *_: ({"dob": PRIVATE}, []), masking=(other,)))
    cli.fake.tool = ("lookup", {})
    cli.run("ask")
    assert cli.fake.tool_answers[0]["status"] == "error"
    assert PRIVATE not in json.dumps(cli.fake.tool_answers) and PRIVATE not in cli.fake.sent()


# --- Retry, structured repair, resume, summaries, history --------------------------------------------------

def test_repair_rebuilds_the_prepared_prompt_and_never_echoes_the_answer(cli, monkeypatch):
    cli.fake.answers = ["first-answer-marker", "second answer"]
    attempts = []
    monkeypatch.setattr(turns, "process_after_turn", lambda *_: attempts.append(1) or
                        (AfterTurnResult(repair=PRIVATE) if len(attempts) == 1 else None))
    cli.run(PRIVATE)
    assert cli.fake.calls == 2
    assert all("first-answer-marker" not in request for request in cli.fake.requests)
    assert all(PRIVATE not in request for request in cli.fake.requests)
    first, second = (json.loads(request) for request in cli.fake.requests)
    assert "Please correct your previous answer" in second["message"] and PRIVATE not in cli.fake.sent()
    # Everything else of the prepared prompt (system, history, context) is repeated unchanged.
    assert first["system"] and {k: v for k, v in second.items() if k != "message"} == {
        k: v for k, v in first.items() if k != "message"}
    assert second["message"].startswith(first["message"])
    assert all("--resume" not in argv for argv in cli.fake.argv)
    assert no_wallet_entries()


def test_revocation_before_repair_stops_the_next_cli_call(cli, monkeypatch, protected_setup):  # noqa: F811
    def repair(*_):
        protected_setup["release_allowed"] = False
        return AfterTurnResult(repair=PRIVATE)
    monkeypatch.setattr(turns, "process_after_turn", repair)
    with pytest.raises(DriverError, match=REFUSED):
        cli.run(PRIVATE)
    assert cli.fake.calls == 1 and PRIVATE not in cli.fake.sent()


def test_no_cli_session_is_resumed_stored_or_left_on_disk(cli, tmp_path):
    cli.chat.session_driver, cli.chat.session_reference, cli.chat.session_tokens = "claude_cli", "old-session", 50
    cli.chat.save()
    cli.run("first")
    cli.run("second")
    assert cli.fake.calls == 2
    assert all("--resume" not in argv and "old-session" not in argv for argv in cli.fake.argv)
    assert all(argv.index("--session-id") for argv in cli.fake.argv)
    stored = AssistantChat.objects.get(pk=cli.chat.pk)
    assert (stored.session_driver, stored.session_reference, stored.session_tokens) == ("", "", 0)
    assert all(existed for existed in cli.fake.root_existed)
    assert not any(os.path.exists(root) for root in cli.fake.roots)


def test_the_second_turn_replays_masked_history_only(cli):
    cli.run(PRIVATE)
    cli.run("follow-up")
    second = json.loads(cli.fake.requests[1])
    assert second["history"][0] == {"role": "user", "content": "[MASKED]"}
    assert PRIVATE not in cli.fake.sent()


@pytest.mark.parametrize("flip", [("standard", "context"), ("context", "standard")])
def test_history_does_not_replay_across_modes(cli, flip):
    first, second = flip
    cli.declare(first)
    cli.run(PRIVATE)
    cli.declare(second)
    frames = []

    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match=REFUSED):
        cli.run("follow-up", collect)
    assert cli.fake.calls == 1
    assert {"type": "notice", "code": "protected_history_unverified"} in frames


def test_a_turn_made_protected_by_a_tool_result_is_not_replayed(cli, monkeypatch):
    # No protected input: only the tool result made this turn protected, so nothing binds it to the route.
    cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    payload = ProtectedPayload("test-source", "tool", "v1", {"date": "synthetic date"})
    monkeypatch.setattr(turns, "tools_for_chat", lookup_tool(lambda *_: (payload, [])))
    cli.fake.tool = ("lookup", {})
    cli.run("ask")
    assert cli.fake.tool_answers[0]["status"] == "ok"
    cli.fake.tool = None
    frames = []

    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match=REFUSED):
        cli.run("follow-up", collect)
    assert cli.fake.calls == 1 and {"type": "notice", "code": "protected_history_unverified"} in frames


def test_history_created_on_the_paid_route_is_not_replayed_to_the_cli(cli, monkeypatch):
    from django_core_micha.assistant.drivers import openai_api
    from django_core_micha.assistant.tests.test_protected_provider_disclosure import CapturingProvider
    declare(cli.settings, {"chat": cli_ready("standard", routes=("openai_api", "claude_cli"))})
    provider = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda name, *_: openai_api.OpenAIDriver(provider)
                        if name == "openai_api" else cli.fake.driver())
    AssistantChat.objects.filter(pk=cli.chat.pk).update(selected_driver="openai_api", selected_model=OPENAI_MODEL)
    cli.run(PRIVATE)  # genuine protected history, written on the paid route
    assert len(provider.requests) == 1 and cli.fake.calls == 0
    AssistantChat.objects.filter(pk=cli.chat.pk).update(selected_driver="claude_cli", selected_model=CLAUDE_MODEL)
    with pytest.raises(DriverError, match=REFUSED):
        cli.run("follow-up")
    assert cli.fake.calls == 0


def test_unbound_tool_history_is_not_replayed_even_when_the_follow_up_declares_an_input(cli, monkeypatch):
    cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    payload = ProtectedPayload("test-source", "tool", "v1", {"date": "synthetic date"})
    monkeypatch.setattr(turns, "tools_for_chat", lookup_tool(lambda *_: (payload, [])))
    cli.fake.tool = ("lookup", {})
    cli.run("ask")
    cli.fake.tool = None
    cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date")
    with pytest.raises(DriverError, match=REFUSED):
        cli.run(PRIVATE)
    assert cli.fake.calls == 1 and PRIVATE not in cli.fake.sent()


def test_turning_the_route_off_refuses_old_history_without_a_cli_call(cli):
    cli.run(PRIVATE)
    cli.declare("standard", support=0)
    with pytest.raises(DriverError, match=REFUSED):
        cli.run("follow-up")
    assert cli.fake.calls == 1


def test_a_summary_never_covers_protected_history(cli, monkeypatch):
    cli.run(PRIVATE)
    AssistantSummary.objects.create(chat=cli.chat, text="Synthetic summary", up_to_sequence=1)
    with pytest.raises(DriverError, match=REFUSED):
        cli.run("follow-up")
    assert cli.fake.calls == 1 and "Synthetic summary" not in cli.fake.sent()


# --- Detector failures, diagnostics, quota -----------------------------------------------------------------

@pytest.mark.parametrize("failure", ["outage", "bad_span"])
def test_detector_failures_refuse_before_disclosure(cli, monkeypatch, failure):
    cli.declare("context")
    cli.settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)

    async def detect(_, text, types):
        if failure == "outage":
            raise RuntimeError("synthetic detector outage")
        return {"schema": 1, "spans": [{"start": 0, "end": len(text) + 9, "type": "person_name"}]}
    monkeypatch.setattr(MaskingDetector, "detect", detect)
    with pytest.raises(DriverError, match=REFUSED):
        cli.run(f"ask {PRIVATE}")
    assert cli.fake.calls == 0 and not cli.fake.requests


def test_cli_stderr_and_logs_never_carry_the_value(cli, caplog):
    cli.fake.stderr = f"echoed {PRIVATE}".encode()
    with caplog.at_level(logging.DEBUG):
        cli.run(PRIVATE)
    assert PRIVATE not in caplog.text


def test_quota_exhaustion_is_one_call_without_reroute_retry_or_debit(cli):
    cli.fake.result = {"type": "result", "status": 429}
    # Under protection the cause collapses into the generic refusal; either way nothing is retried.
    with pytest.raises(DriverError, match=f"quota_exceeded|{REFUSED}"):
        cli.run()
    assert cli.fake.calls == 1
    assert no_wallet_entries()


def test_a_successful_subscription_turn_debits_nothing(cli):
    cli.run()
    assert cli.fake.calls == 1 and no_wallet_entries()
