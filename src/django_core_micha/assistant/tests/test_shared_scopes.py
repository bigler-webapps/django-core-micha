"""Every chat is private to its owner, also in a scope that used to be shared (DCM-CHAT-47).

The retired ``DCM_ASSISTANT_SHARED_SCOPE`` hook is still set in these tests to prove that it has no effect any more.
"""
from unittest.mock import AsyncMock

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.assistant import turns
from django_core_micha.assistant.access import can_view_chat
from django_core_micha.assistant.consumers import CanAccessChatWs, ChatConsumer
from django_core_micha.assistant.group_grant_views import ChatGroupGrantsView
from django_core_micha.assistant.models import AssistantChat, AssistantTurn
from django_core_micha.assistant.views import ChatDetailView, ChatListCreateView, TurnsView

from .release_support import model_row, release  # noqa: F401

pytestmark = pytest.mark.django_db
GROUPS = [{"id": "a", "label": "A", "members": []}]


@pytest.fixture(autouse=True)
def former_shared_scope(release):
    release(models=[model_row("m", efforts=["low", "high"], default_effort="low")])
    with override_settings(DCM_ASSISTANT_SCOPE_PERMISSION=lambda user, scope: scope != "denied",
                           DCM_ASSISTANT_SHARED_SCOPE=lambda scope: scope == "shared",
                           DCM_ASSISTANT_GROUP_CATALOGUE=lambda *_: GROUPS):
        yield


@pytest.fixture
def users():
    return [get_user_model().objects.create_user(username=f"private-{i}", password="pw") for i in range(3)]


@pytest.fixture
def chat(users):
    owner = users[0]
    row = AssistantChat.objects.create(owner=owner, scope="shared", selected_driver="openai_api", selected_model="m")
    AssistantTurn.objects.create(chat=row, sequence=1, user_text="private question", assistant_text="private answer",
                                 state="completed")
    return row


def req(view, method, user, *args, data=None, query=None, **kwargs):
    factory = APIRequestFactory()
    request = (factory.get("/", query or {}) if method == "get"
               else getattr(factory, method)("/", data=data, format="json"))
    force_authenticate(request, user=user)
    return view.as_view()(request, *args, **kwargs)


def test_the_owner_still_has_full_access(users, chat):
    owner = users[0]
    assert len(req(ChatListCreateView, "get", owner, query={"scope": "shared"}).data["results"]) == 1
    assert req(ChatDetailView, "get", owner, chat_id=chat.pk).status_code == 200
    turns_payload = req(TurnsView, "get", owner, chat_id=chat.pk).data["results"]
    assert len(turns_payload) == 1 and "sender_id" not in turns_payload[0]
    assert req(ChatDetailView, "patch", owner, chat_id=chat.pk,
               data={"title": "Mine", "model": "m", "effort": "high"}).status_code == 200


def test_another_user_cannot_list_read_or_change_the_chat(users, chat):
    other = users[1]
    assert req(ChatListCreateView, "get", other, query={"scope": "shared"}).data["results"] == []
    assert req(ChatListCreateView, "get", other, query={"scope": ""}).data["results"] == []
    assert req(ChatDetailView, "get", other, chat_id=chat.pk).status_code == 404
    assert req(TurnsView, "get", other, chat_id=chat.pk).status_code == 404
    assert req(ChatDetailView, "patch", other, chat_id=chat.pk,
               data={"title": "Taken", "model": "m", "effort": "high"}).status_code == 404
    assert req(ChatDetailView, "patch", other, chat_id=chat.pk, data={"archived": True}).status_code == 404
    assert req(ChatDetailView, "delete", other, chat_id=chat.pk).status_code == 404
    chat.refresh_from_db()
    assert chat.title != "Taken" and chat.archived_at is None and chat.selected_effort != "high"
    assert AssistantChat.objects.filter(pk=chat.pk).exists()


def test_another_user_cannot_start_a_turn_or_change_the_grants(users, chat):
    other = users[1]
    with pytest.raises(turns.AccessLost):
        turns._create_turn(chat.pk, other.pk, "hello")
    assert AssistantTurn.objects.filter(chat=chat).count() == 1
    payload = {"group_ids": ["a"], "grant_revision": "0", "catalogue_revision": "ignored"}
    assert req(ChatGroupGrantsView, "get", other, chat_id=chat.pk).status_code == 404
    assert req(ChatGroupGrantsView, "put", other, chat_id=chat.pk, data=payload).status_code == 404
    chat.refresh_from_db()
    assert chat.group_grants is None and chat.grant_revision == 0
    assert req(ChatGroupGrantsView, "put", users[0], chat_id=chat.pk, data=payload).status_code == 200


def test_another_user_cannot_join_the_socket_of_the_chat(users, chat):
    owner, other, _ = users
    consumer = ChatConsumer()
    consumer.get_object = AsyncMock(return_value=chat)
    permission = CanAccessChatWs()
    assert async_to_sync(permission.has_permission)({"user": owner}, consumer) is True
    assert async_to_sync(permission.has_permission)({"user": other}, consumer) is False


def test_an_open_socket_of_another_user_receives_no_frame_and_is_closed(users, chat):
    other = users[1]
    consumer = ChatConsumer()
    consumer.scope = {"user": other, "session": None}
    consumer.send_json, consumer.close = AsyncMock(), AsyncMock()
    consumer._session_valid = AsyncMock(return_value=True)
    consumer.get_object = AsyncMock(return_value=chat)
    consumer._last_group_access = 0
    async_to_sync(consumer.chat_frame)({"frame": {"type": "delta", "text": "private answer"}})
    consumer.send_json.assert_not_awaited()
    consumer.close.assert_awaited_with(code=4403)


def test_a_scope_the_user_may_not_enter_hides_the_chat_from_its_owner_too(users):
    owner = users[0]
    hidden = AssistantChat.objects.create(owner=owner, scope="denied")
    assert can_view_chat(owner, hidden) is False
    assert req(ChatDetailView, "get", owner, chat_id=hidden.pk).status_code == 404


def test_a_turn_runs_for_the_owner_with_the_released_credential(users, chat, monkeypatch):
    from .release_support import CREDENTIALS
    owner = users[0]
    chat.selected_effort = "low"
    chat.save(update_fields=["selected_effort"])
    seen = []

    class Driver:
        async def stream(self, **kwargs):
            seen.append(kwargs["user"].pk)
            yield {"type": "delta", "text": "ok"}

    monkeypatch.setattr(turns, "build_system_prompt", lambda c: "sys")
    monkeypatch.setattr(turns, "tools_for_chat", lambda c: [])
    monkeypatch.setattr(turns, "_make_driver", lambda name, credential: (seen.append((name, credential)) or Driver()))
    row = async_to_sync(turns.run_turn)(chat, owner, "q", AsyncMock())
    row.refresh_from_db()
    assert row.state == "completed" and seen == [("openai_api", CREDENTIALS["OPENAI_API_KEY"]), owner.pk]
