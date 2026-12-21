import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.assistant.models import AssistantChat
from django_core_micha.assistant.views import ChatListCreateView

from .release_support import release  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _release(release):
    release()


@pytest.fixture
def user():
    return get_user_model().objects.create_user(username="chat-list-user", password="secret")


def _chat(owner, title, archived=False):
    return AssistantChat.objects.create(
        owner=owner,
        title=title,
        selected_driver="openai_api",
        selected_model="gpt-4o-mini",
        selected_effort="medium",
        archived_at=timezone.now() if archived else None,
    )


def _list(user, path="/"):
    request = APIRequestFactory().get(path)
    force_authenticate(request, user=user)
    return ChatListCreateView.as_view()(request).data


def test_chat_lists_separate_active_archived_and_other_owners(user):
    active = _chat(user, "Active")
    archived = _chat(user, "Archived", archived=True)
    other = get_user_model().objects.create_user(username="chat-list-other", password="secret")
    _chat(other, "Other active")
    _chat(other, "Other archived", archived=True)

    active_data = _list(user)
    archived_data = _list(user, "/?archived=true")

    assert [row["id"] for row in active_data["results"]] == [str(active.pk)]
    assert [row["id"] for row in archived_data["results"]] == [str(archived.pk)]
    assert active_data.keys() == archived_data.keys() == {"results", "next", "has_more"}


def test_active_chat_cursor_paginates_only_active_chats(user):
    active = [_chat(user, f"Active {index}") for index in range(5)]
    archived = _chat(user, "Archived", archived=True)
    base_time = timezone.now()
    for index, chat in enumerate(active):
        AssistantChat.objects.filter(pk=chat.pk).update(updated_at=base_time - timezone.timedelta(days=index))

    first_page = _list(user, "/?limit=2")
    results = list(first_page["results"])
    assert first_page["has_more"] is True
    assert first_page["next"]

    cursor = first_page["next"]
    while cursor:
        page = _list(user, f"/?limit=2&cursor={cursor}")
        results.extend(page["results"])
        cursor = page["next"]

    assert [row["id"] for row in results] == [str(chat.pk) for chat in active]
    assert str(archived.pk) not in [row["id"] for row in results]


def test_tool_steps_and_sources_return_with_the_history(user):
    from django_core_micha.assistant.models import AssistantTurn
    from django_core_micha.assistant.turns import _finish
    from django_core_micha.assistant.views import TurnsView

    chat = _chat(user, "Tools")
    turn = AssistantTurn.objects.create(chat=chat, sender=user, sequence=1, user_text="q", driver="openai_api",
                                        model="gpt-4o-mini", state="generating")
    assert _finish(turn.pk, "answer", "completed", usage={"input_tokens": 5, "output_tokens": 5}, trace=[
        {"name": "search", "label": "Searching", "sources": [{"id": 1}]},
        {"name": "read", "label": "Reading", "sources": []}])
    request = APIRequestFactory().get("/")
    force_authenticate(request, user=user)
    row = TurnsView.as_view()(request, chat_id=chat.pk).data["results"][0]
    assert row["tool_steps"] == [{"name": "search", "label": "Searching"}, {"name": "read", "label": "Reading"}]
    assert row["sources"] == [{"id": 1}]
