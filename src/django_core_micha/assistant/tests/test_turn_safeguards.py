import asyncio
from unittest.mock import AsyncMock

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

from django_core_micha.assistant import turns
from django_core_micha.assistant.hooks import AfterTurnResult
from django_core_micha.assistant.models import AssistantChat

pytestmark = pytest.mark.django_db


@pytest.fixture
def context(monkeypatch):
    user = get_user_model().objects.create_user(username="safeguard-user", password="test")
    chat = AssistantChat.objects.create(owner=user, scope="research", selected_driver="openai_api", selected_model="test")
    monkeypatch.setattr(turns, "resolve_credential", lambda *_: ("key", "deployment"))
    monkeypatch.setattr(turns, "build_system_prompt", lambda *_: "system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [])
    settings = override_settings(DCM_ASSISTANT_CATALOGUE=[{"driver": "openai_api", "model": "test",
        "name": "test", "efforts": ["low", "medium"], "billing": "pay_per_use", "default": True}])
    with settings:
        yield user, chat


def test_live_access_loss_cancels_running_turn(context, monkeypatch):
    user, chat = context
    class Driver:
        async def stream(self, **kwargs):
            yield {"type": "init"}
            await asyncio.Event().wait()
    monkeypatch.setattr(turns, "_make_driver", lambda *_: Driver())
    checks = []
    def permission(*_):
        checks.append(True)
        return len(checks) == 1
    async def run():
        with pytest.raises(turns.AccessLost):
            await turns.run_turn(chat, user, "question", AsyncMock())
    with override_settings(DCM_ASSISTANT_SCOPE_PERMISSION=permission,
                           DCM_ASSISTANT_LIMITS={"access_recheck_seconds": 1}):
        async_to_sync(run)()
    assert chat.turns.get().state == "cancelled"


def test_structured_repair_keeps_selected_route_and_persists_repaired_answer(context, monkeypatch):
    user, chat = context
    calls = []
    class Driver:
        async def stream(self, **kwargs):
            calls.append(kwargs)
            yield {"type": "delta", "text": "draft" if len(calls) == 1 else "repaired"}
    monkeypatch.setattr(turns, "_make_driver", lambda *_: Driver())
    monkeypatch.setattr(turns, "process_after_turn", lambda c, u, t, text:
        AfterTurnResult(repair="fix") if text == "draft" else AfterTurnResult(text=text))
    with override_settings(DCM_ASSISTANT_SCOPE_PERMISSION=lambda *_: True, DCM_ASSISTANT_STRUCTURED_TURNS=True):
        row = async_to_sync(turns.run_turn)(chat, user, "question", AsyncMock())
    row.refresh_from_db()
    assert len(calls) == 2 and all(call["model"] == "test" for call in calls)
    assert row.assistant_text == "repaired"
