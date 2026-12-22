"""T2: every operand of the fail-closed masking gate refuses on its own, and an app that declares none keeps working.

A chat needs a resolved masking capability when protected categories are configured, the protected-input hook
returns an input, an offered tool declares field rules, protected content is present, or the app declares a
capability at all. A completion needs one for protected categories, protected content or a declared capability.
Each test below turns exactly one operand on (the other fixtures of the masking tests set several at once).
"""
from types import SimpleNamespace as NS

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model

from django_core_micha.assistant import completion, turns
from django_core_micha.assistant.disclosure import FieldSelection, ProtectedCategory, ProtectedInputSpec
from django_core_micha.assistant.drivers import openai_api
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import ToolSpec
from django_core_micha.assistant.masking_modes import WorkloadMasking
from django_core_micha.assistant.models import AssistantChat
from django_core_micha.assistant.tests.subscription_support import declare, store_state
from django_core_micha.assistant.tests.test_protected_provider_disclosure import CapturingProvider

from .release_support import CLAUDE_MODEL, OPENAI_MODEL, install_release, superuser

pytestmark = pytest.mark.django_db
REFUSED = "protected_content_unavailable"


async def emit(frame):
    pass


@pytest.fixture
def plain(settings, monkeypatch, db):
    """An app that configures no categories, no protected input and no capability, on the paid openai route."""
    install_release(settings, models=[OPENAI_MODEL, CLAUDE_MODEL], app_id="synthetic")
    settings.DCM_AI_POLICY_APP_ID, settings.DCM_AI_POLICY_ENVIRONMENT = "synthetic", "test"
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {}
    settings.DCM_ASSISTANT_PROTECTED_INPUT = None
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [])
    monkeypatch.setattr(turns, "build_turn_context", lambda *_, **__: None)
    user = get_user_model().objects.create_user(username="gate-operands")
    chat = AssistantChat.objects.create(owner=user, selected_driver="openai_api", selected_model=OPENAI_MODEL,
                                        selected_effort="low")
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    return NS(user=user, chat=chat, client=client)


def chat_turn(plain):
    return async_to_sync(turns.run_turn)(plain.chat, plain.user, "ordinary question", emit)


def masking_tool(**kwargs):
    selection = FieldSelection("test-source", content={("dob",): "birth_date"})
    return ToolSpec("lookup", "Lookup", "Lookup", {}, lambda *_: ({"dob": "synthetic date"}, []),
                    masking=(selection,), **kwargs)


# --- chat ---------------------------------------------------------------------------------------------------------

def test_an_app_that_declares_none_of_the_operands_still_chats(plain, monkeypatch):
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec("lookup", "Lookup", "Lookup", {},
                                                                        lambda *_: ({"plain": "text"}, []), effect="read")])
    chat_turn(plain)
    assert len(plain.client.requests) == 1


def test_configured_categories_alone_refuse_a_chat_without_a_capability(plain, settings):
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": ProtectedCategory("baseline", {})}
    with pytest.raises(DriverError, match=REFUSED):
        chat_turn(plain)
    assert plain.client.requests == []


def test_a_protected_input_refuses_a_chat_without_a_capability(plain, settings):
    # A protected input names a configured category, so this operand never stands without the categories one.
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1")
    with pytest.raises(DriverError, match=REFUSED):
        chat_turn(plain)
    assert plain.client.requests == []


def test_a_declared_capability_without_the_chat_workload_refuses_a_chat(plain, settings):
    declare(settings, {"completion": WorkloadMasking(True)})
    with pytest.raises(DriverError, match=REFUSED):
        chat_turn(plain)
    assert plain.client.requests == []


def test_a_declared_capability_with_the_chat_workload_lets_the_chat_run(plain, settings):
    declare(settings, {"chat": WorkloadMasking(True)})
    chat_turn(plain)
    assert len(plain.client.requests) == 1


def test_a_tool_with_field_rules_alone_refuses_a_chat_without_a_capability(plain, monkeypatch):
    # No categories, no protected input, no capability: the tool's mandatory rules cannot be applied, so the turn
    # is refused instead of the rules being skipped (MCP fails closed in the same situation).
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [masking_tool(effect="read")])
    with pytest.raises(DriverError, match=REFUSED):
        chat_turn(plain)
    assert plain.client.requests == []


def test_a_tool_with_field_rules_runs_once_the_capability_is_declared(plain, settings, monkeypatch):
    declare(settings, {"chat": WorkloadMasking(True)})
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [masking_tool(effect="read")])
    chat_turn(plain)
    assert len(plain.client.requests) == 1


def test_a_protected_tool_is_refused_on_the_subscription_route_without_a_masking_session(plain, settings, monkeypatch):
    # claude_cli takes protected tool output only through a resolved masking session: with no capability there is none.
    store_state(settings)
    user = superuser("gate-operands-cli")
    chat = AssistantChat.objects.create(owner=user, selected_driver="claude_cli", selected_model=CLAUDE_MODEL,
                                        selected_effort="medium", session_source_id="subscription")
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec(
        "lookup", "Lookup", "Lookup", {}, lambda *_: ({"plain": "text"}, []), protected=True, effect="read")])
    monkeypatch.setattr(turns, "_make_driver", lambda *_: pytest.fail("the CLI must not start"))
    with pytest.raises(DriverError, match=REFUSED):
        async_to_sync(turns.run_turn)(chat, user, "ordinary question", emit)


# --- completion ---------------------------------------------------------------------------------------------------

@pytest.fixture
def completions(plain, monkeypatch):
    calls = []

    async def stream(**kwargs):
        calls.append(kwargs)
        yield {"type": "delta", "text": "answer"}
    monkeypatch.setattr(completion, "_make_driver", lambda *_: NS(stream=stream))
    return NS(user=plain.user, calls=calls)


def complete(completions):
    return async_to_sync(completion.acomplete)(completions.user, prompt="plain question", model=OPENAI_MODEL, effort="low")


def test_an_app_that_declares_none_of_the_operands_still_completes(completions):
    assert complete(completions).text == "answer"
    assert len(completions.calls) == 1


def test_configured_categories_alone_refuse_a_completion_without_a_capability(completions, settings):
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": ProtectedCategory("baseline", {})}
    with pytest.raises(DriverError, match=REFUSED):
        complete(completions)
    assert completions.calls == []


def test_an_unprotected_completion_on_a_paid_route_needs_the_completion_workload(completions, settings):
    # The capability exists but declares no completion workload: an unprotected prompt is refused as well.
    declare(settings, {"chat": WorkloadMasking(True)})
    with pytest.raises(DriverError, match=REFUSED):
        complete(completions)
    assert completions.calls == []
    declare(settings, {"completion": WorkloadMasking(True)})
    assert complete(completions).text == "answer"
    assert len(completions.calls) == 1
