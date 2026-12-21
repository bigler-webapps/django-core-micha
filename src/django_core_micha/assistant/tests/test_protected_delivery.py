import asyncio
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.ai_policy.masking import get_masking_profile as builtin_profile
from django_core_micha.assistant import protected_delivery as delivery
from django_core_micha.assistant.disclosure import ProtectedCategory, Release
from django_core_micha.assistant.models import AssistantChat, AssistantTurn

pytestmark = pytest.mark.django_db
TOKEN = "[NAME_" + "a" * 32 + "]"


@pytest.fixture
def sample(monkeypatch, settings):
    owner = get_user_model().objects.create_user(username="synthetic-owner")
    other = get_user_model().objects.create_user(username="synthetic-other")
    chat = AssistantChat.objects.create(owner=owner)
    receipt = Release("contacts", "release-1", "revision-1", "context", 4, 2)
    turn = AssistantTurn.objects.create(chat=chat, sequence=1, user_text="q", assistant_text="Hello " + TOKEN, state="completed", protected_replay=[asdict(receipt)])
    turn.protected_names = delivery.encode_names(turn.pk, chat.pk, [(receipt, {TOKEN: "Synthetic Name"})])
    turn.save(update_fields=["protected_names"])
    profile = SimpleNamespace(id="context", revision=4, version=2, types={"person_name": True})
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"contacts": ProtectedCategory("context")}
    monkeypatch.setattr("django_core_micha.ai_policy.masking.get_masking_profile", lambda _: profile)
    monkeypatch.setattr(delivery, "release_allowed", lambda user, *args: user.pk == owner.pk)
    return owner, other, chat, turn, receipt, profile


def test_encrypted_mapping_authorization_and_exact_tokens(sample):
    owner, other, chat, turn, receipt, profile = sample
    assert "Synthetic Name" not in turn.protected_names
    assert delivery.display_text(turn, owner, chat) == "Hello Synthetic Name"
    assert delivery.display_text(turn, other, chat) == turn.assistant_text
    turn.assistant_text += " [NAME_" + "b" * 32 + "]"
    assert delivery.display_text(turn, owner, chat).endswith("[NAME_" + "b" * 32 + "]")
    profile.revision += 1  # the stored revision and version no longer take part in the comparison
    assert delivery.display_text(turn, owner, chat) == "Hello Synthetic Name [NAME_" + "b" * 32 + "]"
    profile.types = {"person_name": False}
    assert delivery.display_text(turn, owner, chat) == turn.assistant_text


def _stored_turn(chat, receipt, sequence):
    turn = AssistantTurn.objects.create(chat=chat, sequence=sequence, user_text="q", assistant_text="Hello " + TOKEN,
                                        state="completed", protected_replay=[asdict(receipt)])
    turn.protected_names = delivery.encode_names(turn.pk, chat.pk, [(receipt, {TOKEN: "Synthetic Name"})])
    turn.save(update_fields=["protected_names"])
    return turn


def test_names_of_older_publication_are_restored_by_profile_id_only(sample, monkeypatch):
    owner, _, chat, _, _, _ = sample
    monkeypatch.setattr("django_core_micha.ai_policy.masking.get_masking_profile", builtin_profile)
    older = _stored_turn(chat, Release("contacts", "release-1", "revision-1", "context", 3, 2), 2)
    assert delivery.display_text(older, owner, chat) == "Hello Synthetic Name"
    other_profile = _stored_turn(chat, Release("contacts", "release-1", "revision-1", "baseline", 3, 2), 3)
    assert delivery.display_text(other_profile, owner, chat) == other_profile.assistant_text
    monkeypatch.setattr(delivery, "release_allowed", lambda *args: False)
    assert delivery.display_text(older, owner, chat) == older.assistant_text


def test_tampering_and_binding_fail_closed(sample, monkeypatch):
    owner, _, chat, turn, receipt, _ = sample
    original = turn.protected_names
    turn.protected_names = original[:-3] + "bad"
    assert delivery.display_text(turn, owner, chat) == turn.assistant_text
    turn.protected_names = delivery.encode_names("different", chat.pk, [(receipt, {TOKEN: "Synthetic Name"})])
    assert delivery.display_text(turn, owner, chat) == turn.assistant_text
    turn.protected_names = original
    turn.protected_replay = {"bad": True}
    assert delivery.display_text(turn, owner, chat) == turn.assistant_text
    turn.protected_replay = [asdict(receipt)]
    monkeypatch.setattr(delivery, "release_allowed", lambda *args: False)
    assert delivery.display_text(turn, owner, chat) == turn.assistant_text


def test_rest_refresh_and_normal_dto(sample):
    from django_core_micha.assistant.views import TurnsView
    owner, _, chat, turn, _, _ = sample
    ordinary = AssistantTurn.objects.create(chat=chat, sequence=2, user_text="q", assistant_text="ordinary", state="completed")
    request = APIRequestFactory().get("/")
    force_authenticate(request, user=owner)
    response = TurnsView.as_view()(request, chat_id=chat.pk)
    assert response["Cache-Control"] == "private, no-store"
    assert response.data["results"][0]["assistant_text"] == "Hello Synthetic Name"
    assert response.data["results"][0]["protected_response"] is True
    assert "protected_response" not in response.data["results"][1]


def test_socket_delivery_rechecks_each_recipient(sample, monkeypatch):
    from django_core_micha.assistant import consumers
    owner, other, chat, turn, _, _ = sample
    monkeypatch.setattr(consumers, "can_view_chat", lambda *args: True)
    frame = {"type": "turn", "turn": {"id": str(turn.pk), "protected_response": True, "assistant_text": turn.assistant_text}}
    async def deliver(user):
        c = consumers.ChatConsumer()
        c.scope = {"user": user}
        c.get_object = AsyncMock(return_value=chat)
        c._session_valid = AsyncMock(return_value=True)
        c.send_json = AsyncMock()
        await c._deliver_frame({"type": "delta", "text": TOKEN[:12]})
        await c._deliver_frame({"type": "delta", "text": TOKEN[12:]})
        await c._deliver_frame(frame)
        return c.send_json.await_args_list
    first = async_to_sync(deliver)(owner)
    second = async_to_sync(deliver)(other)
    assert first[-1].args[0]["turn"]["assistant_text"] == "Hello Synthetic Name"
    assert second[-1].args[0]["turn"]["assistant_text"] == turn.assistant_text
    assert frame["turn"]["assistant_text"] == turn.assistant_text


def test_replay_mapping_binding_and_duplicate_cache_entries(sample):
    _, _, chat, turn, receipt, _ = sample
    decoded = delivery.replay_names(turn, chat)
    assert decoded == ((receipt, {TOKEN: "Synthetic Name"}),)
    encoded = delivery.encode_names(turn.pk, chat.pk, list(decoded) * 2)
    turn.protected_names = encoded
    assert delivery.replay_names(turn, chat) == decoded
    turn.protected_names = delivery.encode_names("another", chat.pk, decoded)
    with pytest.raises(ValueError):
        delivery.replay_names(turn, chat)


def test_socket_history_and_shared_frame_recheck(sample, monkeypatch):
    from django_core_micha.assistant import consumers
    owner, other, chat, turn, _, _ = sample
    monkeypatch.setattr(consumers, "reconcile_interrupted", lambda *args: None)
    monkeypatch.setattr(consumers, "can_view_chat", lambda *args: True)
    async def run(user):
        consumer = consumers.ChatConsumer()
        consumer.scope = {"user": user}
        consumer.get_object = AsyncMock(return_value=chat)
        consumer._session_valid = AsyncMock(return_value=True)
        consumer.send_json = AsyncMock()
        consumer.channel_layer = None
        await consumer.post_connect()
        await consumer.chat_frame({"frame": {"type": "turn", "turn": {"id": str(turn.pk), "protected_response": True}}})
        return consumer.send_json.await_args_list
    owner_frames = async_to_sync(run)(owner)
    other_frames = async_to_sync(run)(other)
    assert owner_frames[0].args[0]["turns"][0]["assistant_text"] == "Hello Synthetic Name"
    assert other_frames[0].args[0]["turns"][0]["assistant_text"] == "Hello " + TOKEN
    assert other_frames[1].args[0]["turn"]["assistant_text"] == "Hello " + TOKEN
