import json
from dataclasses import asdict
from types import SimpleNamespace

import pytest
from asgiref.sync import async_to_sync

from django_core_micha.ai_policy import masking
from django_core_micha.assistant import disclosure, turns
from django_core_micha.assistant.disclosure import ProtectedInputSpec, ProtectedPayload, Release
from django_core_micha.assistant.drivers import openai_api
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import AfterTurnResult
from django_core_micha.assistant.models import AssistantTurn
from django_core_micha.assistant.protected_delivery import display_text, encode_names, replay_names

from .masking_support import selected  # noqa: F401
from .release_support import CLAUDE_MODEL, OPENAI_MODEL
from .subscription_support import cli_ready, declare
from .test_protected_input import PRIVATE, chat_setup, emit, protected_setup  # noqa: F401
from .test_protected_provider_disclosure import CapturingProvider
from .test_subscription_chat_protection import cli  # noqa: F401

pytestmark = pytest.mark.django_db
# A has its own category so that its published profile can change without touching B.
A = Release("old-source", "a", "v1", "baseline", 5, 1)
B = Release("test-source", "b", "v1", "baseline", 5, 1)
ALICE, BOB = ("[NAME_" + key * 32 + "]" for key in ("a", "b"))
ANSWER = f"{ALICE} and {BOB}"


@pytest.fixture
def history(cli, settings, monkeypatch):  # noqa: F811
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    profile = masking.MaskingProfile("baseline", 5, 1, {"person_name": True, "birth_date": False}, True)
    category = settings.DCM_ASSISTANT_PROTECTED_CATEGORIES["test-source"]
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": category, "old-source": category}
    state = SimpleNamespace(refused={"a"}, checks=[], calls=[], requests=[], during=None, frames=[],
                            answer=ANSWER, profiles={})
    monkeypatch.setattr(masking, "get_masking_profile", lambda _: profile)
    monkeypatch.setattr(disclosure, "_profile", lambda name: (category, state.profiles.get(name, profile)))

    def check(user, chat, category, key, version):
        state.checks.append(key)
        return key not in state.refused

    settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = check
    declare(settings, {"chat": cli_ready(routes=("openai_api", "claude_cli"))})
    cli.chat.selected_driver, cli.chat.selected_model = "openai_api", OPENAI_MODEL
    cli.chat.save(update_fields=["selected_driver", "selected_model"])
    alice, bob = (A, {ALICE: "Alice Example"}), (B, {BOB: "Bob Example"})
    for index, (text, records, names) in enumerate(((ALICE, [A], [alice]), (ANSWER, [A, B], [alice, bob])), 1):
        row = AssistantTurn.objects.create(
            chat=cli.chat, sequence=index, state="completed", user_text=f"Question {index}",
            assistant_text=f"Answer {index} {text}", protected_replay=[asdict(record) for record in records])
        row.protected_names = encode_names(row.pk, cli.chat.pk, names)
        row.save(update_fields=["protected_names"])

    class Provider:
        async def stream(self, **kwargs):
            state.calls.append(kwargs["messages"])
            state.requests.append(str(kwargs))
            yield {"type": "delta", "text": state.answer}
            if state.during:
                state.during()

    monkeypatch.setattr(turns, "_make_driver", lambda *_: Provider())

    async def collect(frame):
        state.frames.append(frame)

    state.run = lambda: cli.run("Next question", collect)
    return state


def use_subscription(history, cli, monkeypatch):  # noqa: F811
    cli.chat.selected_driver, cli.chat.selected_model = "claude_cli", CLAUDE_MODEL
    cli.chat.save(update_fields=["selected_driver", "selected_model"])
    cli.fake.answers = [history.answer]
    monkeypatch.setattr(turns, "_make_driver", lambda *_: cli.fake.driver())


@pytest.mark.parametrize("subscription", [False, True])
def test_only_allowed_names_and_records_survive(history, cli, subscription, monkeypatch):  # noqa: F811
    if subscription:
        use_subscription(history, cli, monkeypatch)
    row = history.run()
    messages = json.loads(cli.fake.requests[0])["history"] if subscription else history.calls[0][:-1]
    assert [item["content"] for item in messages] == [
        "Question 1", f"Answer 1 {ALICE}", "Question 2", f"Answer 2 {ANSWER}"]
    assert "Alice Example" not in (cli.fake.sent() if subscription else str(history.requests))
    assert row.state == "completed" and row.assistant_text == ANSWER
    assert row.protected_replay == [asdict(B)]
    assert replay_names(row, cli.chat) == ((B, {BOB: "Bob Example"}),)
    assert display_text(row, cli.user, cli.chat) == f"{ALICE} and Bob Example"
    assert display_text(cli.chat.turns.get(sequence=1), cli.user, cli.chat) == f"Answer 1 {ALICE}"
    assert display_text(cli.chat.turns.get(sequence=2), cli.user, cli.chat) == f"Answer 2 {ALICE} and Bob Example"
    assert not any(frame["type"] == "notice" for frame in history.frames)
    history.checks.clear()
    assert history.run().protected_replay == [asdict(B)]
    assert "a" not in history.checks and "b" in history.checks


def test_a_withdrawn_name_written_in_clear_by_the_provider_is_masked(history, cli):  # noqa: F811
    history.answer = f"Alice Example and {BOB}"
    row = history.run()
    assert row.assistant_text == ANSWER
    assert display_text(row, cli.user, cli.chat) == f"{ALICE} and Bob Example"
    assert replay_names(row, cli.chat) == ((B, {BOB: "Bob Example"}),)
    assert "Alice Example" not in str(history.frames)


@pytest.mark.parametrize("subscription", [False, True])
def test_inherited_withdrawal_during_generation(history, cli, subscription, monkeypatch):  # noqa: F811
    history.refused.clear()

    def withdraw():
        history.refused.add("a")

    if subscription:
        use_subscription(history, cli, monkeypatch)
        cli.fake.after_prompt = withdraw
    else:
        history.during = withdraw
    row = history.run()
    assert (cli.fake.calls if subscription else len(history.calls)) == 1
    assert row.state == "completed" and row.assistant_text == ANSWER
    assert row.protected_replay == [asdict(B)]
    assert replay_names(row, cli.chat) == ((B, {BOB: "Bob Example"}),)
    assert display_text(row, cli.user, cli.chat) == f"{ALICE} and Bob Example"


def test_inherited_withdrawal_during_repair(history, monkeypatch):
    history.refused.clear()
    history.during = lambda: history.refused.add("a")
    monkeypatch.setattr(turns, "process_after_turn", lambda *_:
                        AfterTurnResult(repair="Alice Example") if len(history.calls) == 1 else None)
    row = history.run()
    assert len(history.calls) == 2 and "Alice Example" not in str(history.calls)
    assert row.protected_replay == [asdict(B)] and row.assistant_text == ANSWER


@pytest.mark.parametrize("moment", ["before", "during"])
def test_a_changed_profile_of_a_dropped_record_stops_the_turn(history, moment):
    assert history.run().protected_replay == [asdict(B)]
    changed = masking.MaskingProfile("baseline", 6, 1, {"person_name": True, "birth_date": False}, True)

    def change():
        history.profiles["old-source"] = changed

    if moment == "before":
        change()
    else:
        history.during = change
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        history.run()
    assert len(history.calls) == (1 if moment == "before" else 2)


@pytest.mark.parametrize("damage", ["empty_identifier", "float_identifier", "not_a_list"])
def test_an_invalid_stored_replay_stops_the_turn(history, cli, damage):  # noqa: F811
    assert history.run().protected_replay == [asdict(B)]
    latest = cli.chat.turns.order_by("-sequence").first()
    if damage == "not_a_list":
        latest.protected_replay = {}
    else:
        latest.protected_replay[0]["release_id"] = "" if damage == "empty_identifier" else 1.5
    # Without stored names, only the validation of the replay records themselves can refuse the turn.
    latest.protected_names = ""
    latest.save(update_fields=["protected_replay", "protected_names"])
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        history.run()
    assert len(history.calls) == 1


@pytest.mark.parametrize("fault", ["missing", "raised", "nonbool", "profile", "record", "names", "capability",
                                   "input", "fresh", "redisclose", "refused_again", "flapping"])
def test_after_skipping_one_release_other_failures_still_stop_the_turn(history, cli, settings, monkeypatch, fault):
    assert history.run().protected_replay == [asdict(B)]
    latest = cli.chat.turns.order_by("-sequence").first()
    if fault == "missing":
        del settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK
    elif fault == "raised":
        def broken(*_):
            raise RuntimeError
        settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = broken
    elif fault == "nonbool":
        settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = lambda *_: 0
    elif fault == "flapping":
        # A refusal is only taken as one when the check says an explicit False twice; False then True is a fault.
        answers = iter([False] + [True] * 20)
        settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = lambda *_: next(answers)
    elif fault == "profile":
        latest.protected_replay[0]["profile_revision"] = 6
        latest.save(update_fields=["protected_replay"])
        history.refused.add("b")
    elif fault == "record":
        del latest.protected_replay[0]["profile_version"]
        latest.save(update_fields=["protected_replay"])
    elif fault == "names":
        latest.protected_names = "damaged"
        latest.save(update_fields=["protected_names"])
    elif fault == "capability":
        settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    elif fault == "input":
        latest.protected_input = {"text": "unverified"}
        latest.save(update_fields=["protected_input"])
    else:
        key = {"fresh": "c", "redisclose": "b", "refused_again": "a"}[fault]
        category = "old-source" if key == "a" else "test-source"
        monkeypatch.setattr(turns, "build_turn_context", lambda *_, **__:
                            ProtectedPayload(category, key, "v1", {"date": "synthetic date"}))
        history.during = lambda: history.refused.add(key)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        history.run()
    # One call is the setup turn; a second one only where the release was still allowed at dispatch.
    assert len(history.calls) == (2 if fault in ("fresh", "redisclose") else 1)


def test_an_earlier_protected_message_release_withdrawn_during_generation_stops_the_turn(
        chat_setup, settings, monkeypatch):  # noqa: F811
    user, chat = chat_setup
    refused = set()
    settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = lambda user, chat, category, key, version: key not in refused
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "first", "v1", "birth_date")
    async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "second", "v1", "birth_date")
    create = client.responses.create

    async def withdraw_after_dispatch(**request):
        stream = await create(**request)
        refused.add("first")
        return stream

    client.responses.create = withdraw_after_dispatch
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    assert len(client.requests) == 2
    assert chat.turns.order_by("-sequence").first().state == "failed"
