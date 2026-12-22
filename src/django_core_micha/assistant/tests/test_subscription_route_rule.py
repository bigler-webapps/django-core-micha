"""The subscription route rule: open to a superuser while the stored state's operator switch is on."""
import pytest
from django.contrib.auth import get_user_model

from django_core_micha.ai_policy.models import AIConfigState
from django_core_micha.assistant import model_choice
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.models import AssistantChat
from django_core_micha.assistant.subscription_route import REVISION, check_subscription_evidence, route_open
from django_core_micha.assistant.tests.subscription_support import Switch, store_state

from .release_support import CLAUDE_MODEL, superuser

pytestmark = pytest.mark.django_db


@pytest.fixture
def switch(settings):
    store_state(settings)  # the switch is on
    return Switch(settings)


def test_the_route_is_open_to_a_superuser_while_the_switch_is_on(switch):
    operator = superuser()
    chat = AssistantChat.objects.create(owner=operator)
    assert route_open(operator) is True
    assert check_subscription_evidence(operator, "chat", chat) == REVISION
    assert check_subscription_evidence(operator, "completion") == REVISION


def test_the_route_is_closed_with_the_switch_off(switch):
    operator = superuser()
    switch.off()
    assert route_open(operator) is False
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        check_subscription_evidence(operator, "completion")


def test_the_route_is_closed_to_a_user_who_is_not_a_superuser(switch):
    user = get_user_model().objects.create_user(username="plain-user", password="pw")
    chat = AssistantChat.objects.create(owner=user)
    assert route_open(user) is False
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        check_subscription_evidence(user, "chat", chat)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        check_subscription_evidence(user, "completion")


def test_the_route_is_closed_to_an_inactive_superuser_and_without_a_stored_state(switch):
    operator = superuser()
    type(operator).objects.filter(pk=operator.pk).update(is_active=False)
    operator.refresh_from_db()
    assert route_open(operator) is False
    type(operator).objects.filter(pk=operator.pk).update(is_active=True)
    operator.refresh_from_db()
    assert route_open(operator) is True
    AIConfigState.objects.all().delete()
    assert route_open(operator) is False


@pytest.mark.parametrize("guarded", [False, True])
def test_a_superuser_demoted_during_a_running_turn_gets_no_further_provider_call(
        switch, settings, monkeypatch, tmp_path, guarded):
    """The in-memory user (what an open socket keeps) still says superuser: only the database row decides."""
    from asgiref.sync import async_to_sync

    from django_core_micha.assistant import turns
    from django_core_micha.assistant.hooks import AfterTurnResult
    from django_core_micha.assistant.tests.subscription_support import FakeCli, cli_ready, declare

    operator = superuser("demoted-operator")
    settings.DCM_ASSISTANT_CLI_ROOT = str(tmp_path)
    chat = AssistantChat.objects.create(owner=operator, selected_driver="claude_cli", selected_model=CLAUDE_MODEL,
                                        selected_effort="medium", session_source_id="subscription")
    calls = []
    if guarded:
        declare(settings, {"chat": cli_ready("standard")})  # the masking guard re-reads the user as well
        fake = FakeCli(monkeypatch)
        driver = fake.driver()
        calls = fake.requests
    else:
        class Driver:
            async def stream(self, **kwargs):
                calls.append(kwargs)
                yield {"type": "delta", "text": "first answer"}
        driver = Driver()

    def demote_and_ask_for_a_repair(*_):
        # The operator loses the flag while the turn is running; the object held in memory is not refreshed.
        type(operator).objects.filter(pk=operator.pk).update(is_superuser=False)
        return AfterTurnResult(repair="Please check the answer")

    monkeypatch.setattr(turns, "build_system_prompt", lambda current: "system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda current: [])
    monkeypatch.setattr(turns, "_make_driver", lambda *args: driver)
    monkeypatch.setattr(turns, "process_after_turn", demote_and_ask_for_a_repair)
    assert operator.is_superuser is True
    frames = []

    async def emit(frame):
        frames.append(frame)

    with pytest.raises(DriverError) as caught:
        async_to_sync(turns.run_turn)(chat, operator, "question", emit)
    # The unguarded turn stops at the per-call route check; under masking the guard re-reads the actor and ends the turn.
    assert caught.value.code == ("access_lost" if guarded else "unavailable")
    assert len(calls) == 1  # the repair round never reached the provider
    assert not any(frame.get("type") == "error" and frame.get("code") == "provider_error" for frame in frames)
    assert route_open(operator) is False  # the stale in-memory flag is not what decides


def test_a_claude_model_takes_the_subscription_route_only_while_the_route_is_open(switch):
    operator = superuser()
    plain = get_user_model().objects.create_user(username="plain-user", password="pw")
    assert model_choice.resolve(operator, CLAUDE_MODEL).driver == "claude_cli"
    assert model_choice.resolve(plain, CLAUDE_MODEL).driver == "anthropic_api"
    switch.off()
    assert model_choice.resolve(operator, CLAUDE_MODEL).driver == "anthropic_api"
