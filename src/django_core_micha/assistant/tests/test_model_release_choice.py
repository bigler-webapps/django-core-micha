"""The assistant offers and accepts only the released models of the stored configuration state.

The catalogue, chat create and chat patch views answer from the state of the moment; a refusal (unreleased model,
unreleased effort) happens before any provider is contacted: a tripwire on every driver and SDK constructor proves it.
"""
from types import SimpleNamespace as NS

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.assistant import completion, turns
from django_core_micha.assistant.drivers.anthropic_api import AnthropicDriver
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.drivers.claude_cli import ClaudeCliDriver
from django_core_micha.assistant.drivers.openai_api import OpenAIDriver
from django_core_micha.assistant.models import AssistantChat, AssistantTurn
from django_core_micha.assistant.views import CatalogueView, ChatDetailView, ChatListCreateView

from .release_support import CLAUDE_MODEL, CREDENTIALS, OPENAI_MODEL, model_row, release  # noqa: F401

pytestmark = pytest.mark.django_db

LUNA = "gpt-6-luna"
ROW_A = model_row(OPENAI_MODEL, efforts=["low", "high"], default_effort="high")
ROW_B = model_row(CLAUDE_MODEL, efforts=["low", "medium"], default_effort="low")
ROW_C = model_row(LUNA, tier="schnell", efforts=["medium"], default_effort="medium")


@pytest.fixture
def user():
    return get_user_model().objects.create_user(username="release-choice-user", password="secret")


@pytest.fixture
def contacted(monkeypatch):
    """Every way to reach a provider raises and is recorded; a refusal must leave the list empty."""
    seen = []

    def tripwire(name):
        def blocked(*_args, **_kwargs):
            seen.append(name)
            raise AssertionError(f"provider contacted: {name}")
        return blocked
    monkeypatch.setattr("openai.AsyncOpenAI", tripwire("openai sdk"))
    monkeypatch.setattr("anthropic.AsyncAnthropic", tripwire("anthropic sdk"))
    for driver_class in (OpenAIDriver, AnthropicDriver, ClaudeCliDriver):
        monkeypatch.setattr(driver_class, "__init__", tripwire(driver_class.__name__))
    monkeypatch.setattr(turns, "_make_driver", tripwire("turns._make_driver"))
    monkeypatch.setattr(completion, "_make_driver", tripwire("completion._make_driver"))
    return seen


def _api(view, user, method="get", data=None, **kwargs):
    request = getattr(APIRequestFactory(), method)("/", data=data or {}, format="json")
    force_authenticate(request, user=user)
    return view.as_view()(request, **kwargs)


def _chat(user, model=OPENAI_MODEL, effort="high"):
    return AssistantChat.objects.create(owner=user, selected_driver="openai_api", selected_model=model,
                                        selected_effort=effort)


def _ids(user):
    return [entry["id"] for entry in _api(CatalogueView, user).data["entries"]]


def test_catalogue_offers_exactly_the_released_models_with_their_efforts(user, release):
    release(models=[ROW_A, ROW_B], default=CLAUDE_MODEL)
    data = _api(CatalogueView, user).data
    assert data["default"] == {"model": CLAUDE_MODEL, "effort": "low"}
    assert data["entries"] == [
        {"id": OPENAI_MODEL, "model": OPENAI_MODEL, "family": "openai", "provider": "openai", "tier": "standard",
         "efforts": ["low", "high"], "default_effort": "high", "default": False, "route": "api"},
        {"id": CLAUDE_MODEL, "model": CLAUDE_MODEL, "family": "claude", "provider": "claude", "tier": "standard",
         "efforts": ["low", "medium"], "default_effort": "low", "default": True, "route": "api"}]
    assert LUNA not in [entry["id"] for entry in data["entries"]]


def test_a_changed_state_changes_what_is_offered_at_the_next_request(user, release):
    chat = _chat(user)
    release(models=[ROW_A])
    assert _ids(user) == [OPENAI_MODEL]
    release(models=[ROW_A, ROW_B], default=CLAUDE_MODEL)
    assert _ids(user) == [OPENAI_MODEL, CLAUDE_MODEL]
    assert _api(CatalogueView, user).data["default"] == {"model": CLAUDE_MODEL, "effort": "low"}
    release(models=[ROW_C])
    data = _api(CatalogueView, user).data
    assert [entry["id"] for entry in data["entries"]] == [LUNA] and data["default"] == {"model": LUNA, "effort": "medium"}
    # Nothing of the offer is cached on a chat, and a chat created now follows the new state.
    chat.refresh_from_db()
    assert (chat.selected_model, chat.selected_effort) == (OPENAI_MODEL, "high")
    created = _api(ChatListCreateView, user, method="post")
    assert created.status_code == 201 and (created.data["model"], created.data["effort"]) == (LUNA, "medium")


def test_chat_create_accepts_only_released_models_and_preselects_the_default_effort(user, release, contacted):
    release(models=[ROW_A, ROW_B], default=OPENAI_MODEL)
    default = _api(ChatListCreateView, user, method="post")
    assert default.status_code == 201
    assert (default.data["model"], default.data["effort"], default.data["driver"]) == (OPENAI_MODEL, "high", "openai_api")
    other = _api(ChatListCreateView, user, method="post", data={"model": CLAUDE_MODEL})
    assert (other.data["model"], other.data["effort"], other.data["driver"]) == (CLAUDE_MODEL, "low", "anthropic_api")
    picked = _api(ChatListCreateView, user, method="post", data={"model": OPENAI_MODEL, "effort": "low"})
    assert (picked.data["model"], picked.data["effort"]) == (OPENAI_MODEL, "low")
    before = AssistantChat.objects.count()
    refused = _api(ChatListCreateView, user, method="post", data={"model": LUNA})
    assert refused.status_code == 400 and refused.data == {"code": "model_not_released", "error": "model_not_released"}
    assert AssistantChat.objects.count() == before and contacted == []


def test_chat_create_refuses_an_unreleased_effort_before_any_provider_call(user, release, contacted):
    release(models=[ROW_A, ROW_B], default=OPENAI_MODEL)
    for body in ({"model": OPENAI_MODEL, "effort": "medium"}, {"model": CLAUDE_MODEL, "effort": "high"},
                 {"model": OPENAI_MODEL, "effort": "extreme"}):
        refused = _api(ChatListCreateView, user, method="post", data=body)
        assert refused.status_code == 400 and refused.data["code"] == "invalid_selection"
    assert not AssistantChat.objects.exists() and contacted == []


def test_chat_patch_accepts_only_released_models_and_efforts(user, release, contacted):
    release(models=[ROW_A, ROW_B], default=OPENAI_MODEL)
    chat = _chat(user)
    switched = _api(ChatDetailView, user, method="patch", data={"model": CLAUDE_MODEL}, chat_id=chat.pk)
    assert switched.status_code == 200
    assert (switched.data["model"], switched.data["effort"], switched.data["driver"]) == (CLAUDE_MODEL, "low", "anthropic_api")
    lowered = _api(ChatDetailView, user, method="patch", data={"effort": "medium"}, chat_id=chat.pk)
    assert lowered.status_code == 200 and lowered.data["effort"] == "medium"
    chat.refresh_from_db()
    assert (chat.selected_model, chat.selected_effort) == (CLAUDE_MODEL, "medium")
    for body, code in (({"model": LUNA}, "model_not_released"), ({"effort": "high"}, "invalid_selection"),
                       ({"model": OPENAI_MODEL, "effort": "max"}, "invalid_selection")):
        refused = _api(ChatDetailView, user, method="patch", data=body, chat_id=chat.pk)
        assert refused.status_code == 400 and refused.data["code"] == code
    chat.refresh_from_db()
    assert (chat.selected_model, chat.selected_effort) == (CLAUDE_MODEL, "medium") and contacted == []


def test_a_stored_model_that_is_no_longer_released_falls_back_to_the_default_at_the_next_turn(
        user, release, monkeypatch):
    chat = _chat(user)
    release(models=[ROW_B, ROW_C], default=LUNA)
    seen, made = [], []

    class Driver:
        async def stream(self, **kwargs):
            seen.append(kwargs)
            yield {"type": "delta", "text": "ok"}
    monkeypatch.setattr(turns, "build_system_prompt", lambda *_: "system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [])
    monkeypatch.setattr(turns, "_make_driver", lambda *args: made.append(args) or Driver())

    async def emit(_frame):
        pass

    async def run():
        return await turns.run_turn(chat, user, "question", emit)
    async_to_sync(run)()
    turn = AssistantTurn.objects.get(chat=chat)
    assert (turn.state, turn.model, turn.effort) == ("completed", LUNA, "medium")
    assert seen[0]["model"] == LUNA and made == [("openai_api", CREDENTIALS["OPENAI_API_KEY"])]
    chat.refresh_from_db()
    assert (chat.selected_model, chat.selected_effort) == (LUNA, "medium")


def test_acomplete_refuses_an_unreleased_model_or_effort_before_any_provider_call(user, release, contacted):
    release(models=[ROW_A, ROW_B], default=OPENAI_MODEL)
    for options, code in (({"model": LUNA}, "model_not_released"),
                          ({"model": OPENAI_MODEL, "effort": "max"}, "invalid_selection"),
                          ({"model": CLAUDE_MODEL, "effort": "high"}, "invalid_selection")):
        with pytest.raises(DriverError) as error:
            async_to_sync(completion.acomplete)(user, prompt="hello", **options)
        assert error.value.code == code
    assert contacted == []


def test_acomplete_runs_a_released_model_and_the_state_default(user, release, monkeypatch):
    release(models=[ROW_A, ROW_B], default=CLAUDE_MODEL)
    calls = []

    class Provider:
        async def stream(self, **kwargs):
            calls.append(kwargs)
            yield {"type": "delta", "text": "ok"}
    monkeypatch.setattr(completion, "_make_driver", lambda *_: Provider())
    async_to_sync(completion.acomplete)(user, prompt="hello", model=OPENAI_MODEL)
    async_to_sync(completion.acomplete)(user, prompt="hello")
    assert [(call["model"], call["effort"]) for call in calls] == [(OPENAI_MODEL, "high"), (CLAUDE_MODEL, "low")]
