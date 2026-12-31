"""The app's per-chat rule (``DCM_ASSISTANT_SUBSCRIPTION_ALLOWED``) only narrows the subscription route.

Synthetic data only; a fake CLI process and a fake provider client record what they are given.
"""
import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant import completion, model_choice, title, turns
from django_core_micha.assistant.drivers.anthropic_api import AnthropicDriver
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import AfterTurnResult
from django_core_micha.assistant.models import AssistantChat, AssistantSummary, AssistantTurn
from django_core_micha.assistant.subscription_route import REVISION, check_subscription_evidence, route_open
from django_core_micha.assistant.views import ChatListCreateView

from .masking_support import PRIVATE, selected  # noqa: F401
from .release_support import CLAUDE_MODEL, install_release, model_row, superuser
from .subscription_support import APP_ID, FakeCli, Switch, cli_ready, declare
from .test_protected_input import chat_setup, protected_setup  # noqa: F401
from .test_subscription_chat_protection import cli  # noqa: F401
from .test_turn_guard_bracketing import Client

pytestmark = pytest.mark.django_db


class Rule:
    def __init__(self):
        self.answer, self.asked = True, []

    def __call__(self, user, chat):
        self.asked.append((user.pk, chat.pk))
        return self.answer


@pytest.fixture
def switch(settings, monkeypatch, tmp_path):
    """A fast claude model (so that it also writes titles), the operator switch on, no hooks of the turn."""
    install_release(settings, models=[model_row(CLAUDE_MODEL, tier="schnell")], operator_subscription=True,
                    app_id=APP_ID)
    settings.DCM_ASSISTANT_CLI_ROOT = str(tmp_path)
    monkeypatch.setattr(turns, "build_system_prompt", lambda _chat: "system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda _chat: [])
    return Switch(settings)


@pytest.fixture
def rule(settings):
    rule = Rule()
    settings.DCM_ASSISTANT_SUBSCRIPTION_ALLOWED = rule
    return rule


def subscription_chat(owner):
    return AssistantChat.objects.create(owner=owner, selected_driver="claude_cli", selected_model=CLAUDE_MODEL,
                                        selected_effort="medium")


async def emit(_frame):
    return None


@pytest.mark.parametrize("allowed", [False, True])
def test_the_turn_title_and_summary_of_a_chat_take_the_route_its_rule_allows(switch, rule, monkeypatch, allowed):
    rule.answer = allowed
    operator = superuser()
    chat = subscription_chat(operator)
    for sequence in (1, 2):
        AssistantTurn.objects.create(chat=chat, sequence=sequence, user_text="old question",
                                     assistant_text="old answer", state="completed")
    fake, paid, routes = FakeCli(monkeypatch), Client(), []

    def make(name, _credential):
        routes.append(name)
        return fake.driver() if name == "claude_cli" else AnthropicDriver(paid)
    monkeypatch.setattr(turns, "_make_driver", make)
    monkeypatch.setattr(completion, "_make_driver", make)

    with override_settings(DCM_ASSISTANT_LIMITS={"context_limit_tokens": 1, "summary_keep_turns": 1}):
        turn = async_to_sync(turns.run_turn)(chat, operator, "question", emit)
    # The chat had no title yet, so this completed turn gave it the short one.
    assert async_to_sync(title.generate_title)(turn, operator, "question") is not None

    assert turn.state == "completed" and AssistantSummary.objects.filter(chat=chat).exists()
    assert routes == ["claude_cli" if allowed else "anthropic_api"] * 3
    assert (fake.calls, len(paid.requests)) == ((3, 0) if allowed else (0, 3))
    rows = list(AIGuardReservation.objects.all())
    assert sorted(row.purpose for row in rows) == ["chat", "summary", "title"]
    assert {(row.group, row.mode, row.status) for row in rows} == {("operator", "free", "settled")}


@pytest.mark.parametrize("guarded", [False, True])
def test_a_rule_whose_answer_changes_during_a_turn_ends_it_and_the_next_turn_takes_the_api_route(
        switch, rule, settings, monkeypatch, guarded):
    if guarded:
        declare(settings, {"chat": cli_ready("standard", routes=("claude_cli", "anthropic_api"))})
    operator = superuser()
    chat = subscription_chat(operator)
    fake, routes = FakeCli(monkeypatch), []

    class Paid:
        async def stream(self, **_kwargs):
            yield {"type": "delta", "text": "paid answer"}

    def make(name, _credential):
        routes.append(name)
        return fake.driver() if name == "claude_cli" else Paid()

    def refuse_and_ask_for_a_repair(*_):
        if not rule.answer:
            return None
        rule.answer = False
        return AfterTurnResult(repair="Please check the answer")
    monkeypatch.setattr(turns, "_make_driver", make)
    monkeypatch.setattr(turns, "process_after_turn", refuse_and_ask_for_a_repair)

    with pytest.raises(DriverError) as caught:
        async_to_sync(turns.run_turn)(chat, operator, "question", emit)
    assert caught.value.code == ("access_lost" if guarded else "unavailable")
    assert fake.calls == 1 and routes == ["claude_cli"]

    turn = async_to_sync(turns.run_turn)(chat, operator, "again", emit)
    assert turn.state == "completed" and turn.driver == "anthropic_api"
    assert fake.calls == 1 and routes == ["claude_cli", "anthropic_api"]


def test_an_answer_produced_after_the_rule_refused_is_withheld(cli, rule):  # noqa: F811
    cli.fake.after_prompt = lambda: setattr(rule, "answer", False)
    frames = []

    async def collect(frame):
        frames.append(frame)

    with pytest.raises(turns.AccessLost) as caught:
        cli.run(PRIVATE, collect)
    assert caught.value.code == "access_lost" and cli.fake.calls == 1
    assert not [frame for frame in frames if frame["type"] in ("delta", "turn")]
    assert "Synthetic answer" not in str(frames)
    turn = cli.chat.turns.get()
    assert (turn.state, turn.error_code, turn.assistant_text) == ("cancelled", "cancelled", "")


@pytest.mark.parametrize("allowed,route", [(False, "anthropic_api"), (True, "claude_cli")])
def test_creating_a_chat_asks_the_rule_about_the_unsaved_draft(switch, settings, allowed, route):
    seen = []

    def draft_rule(user, chat):
        seen.append((chat._state.adding, chat.pk, chat.owner_id, chat.scope))
        return allowed
    settings.DCM_ASSISTANT_SUBSCRIPTION_ALLOWED = draft_rule
    operator = superuser()
    request = APIRequestFactory().post("/chats/", {"model": CLAUDE_MODEL}, format="json")
    force_authenticate(request, user=operator)

    assert ChatListCreateView.as_view()(request).status_code == 201
    assert AssistantChat.objects.get(owner=operator).selected_driver == route
    assert seen and {(adding, owner, scope) for adding, _, owner, scope in seen} == {(True, operator.pk, "")}
    assert not AssistantChat.objects.filter(pk__in=[pk for _, pk, _, _ in seen]).exists()


def test_a_database_error_in_the_rule_refuses_and_leaves_the_transaction_usable(switch, settings):
    def failing_query(_user, chat):
        AssistantChat.objects.filter(pk=chat.pk).update(title="written by the rule")
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM synthetic_missing_table")
    settings.DCM_ASSISTANT_SUBSCRIPTION_ALLOWED = failing_query
    operator = superuser()
    with transaction.atomic():
        chat = subscription_chat(operator)
        assert route_open(operator, chat) is False
        chat.refresh_from_db()
        assert chat.title == "New chat"  # what the rule wrote is rolled back with its failed query


def _raising(*_):
    raise RuntimeError("synthetic rule failure")


@pytest.mark.parametrize("broken", [_raising, lambda *_: 1, lambda *_: "yes", lambda *_: None,
                                    "missing_module.rule"],
                         ids=["raises", "returns-int", "returns-str", "returns-none", "unimportable"])
def test_a_rule_that_fails_or_answers_no_bool_refuses_the_chat_but_not_an_apps_own_completion(
        switch, settings, broken):
    settings.DCM_ASSISTANT_SUBSCRIPTION_ALLOWED = broken
    operator = superuser()
    chat = subscription_chat(operator)
    assert route_open(operator, chat) is False
    assert model_choice.resolve(operator, CLAUDE_MODEL, chat=chat).driver == "anthropic_api"
    for workload, options in (("chat", {"chat": chat}), ("completion", {"route_chat": chat})):
        with pytest.raises(DriverError, match="protected_content_unavailable"):
            check_subscription_evidence(operator, workload, **options)
    assert check_subscription_evidence(operator, "completion") == REVISION
    assert model_choice.resolve(operator, CLAUDE_MODEL).driver == "claude_cli"


def test_the_rule_never_opens_the_route(switch, rule):
    plain = get_user_model().objects.create_user(username="plain-user", password="pw")
    operator = superuser()
    own, foreign = subscription_chat(operator), subscription_chat(plain)
    assert route_open(plain, foreign) is False
    assert model_choice.resolve(plain, CLAUDE_MODEL, chat=foreign).driver == "anthropic_api"
    for chat in (own, foreign):
        with pytest.raises(DriverError):
            check_subscription_evidence(plain, "chat", chat)
    with pytest.raises(DriverError):
        check_subscription_evidence(operator, "completion", route_chat=foreign)  # not the operator's own chat
    switch.off()
    assert route_open(operator, own) is False
    with pytest.raises(DriverError):
        check_subscription_evidence(operator, "chat", own)
    assert rule.asked == []
