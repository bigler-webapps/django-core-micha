"""What the messaging keeps when an account is deleted, whoever deletes it."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import override_settings
from PIL import Image
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from django_core_micha.auth.views import BaseUserViewSet
from django_core_micha.messaging.attachments import create_attachment
from django_core_micha.messaging.crypto import decrypt_text, register_messaging_app
from django_core_micha.messaging.models import (Conversation, ConversationParticipant, Message, MessageAttachment,
                                                MessagingApp, MessagingScope, MessageThreadReceipt)
from django_core_micha.messaging.policy import MembershipSnapshot, register_messaging_policy, unregister_messaging_policy
from django_core_micha.messaging.services import create_conversation, create_poll, open_direct, send_message

User = get_user_model()


class Policy:
    def can_open_direct(self, **kwargs): return True
    def can_view_conversation(self, **kwargs): return True
    def can_post(self, **kwargs): return True
    def moderation_rights(self, **kwargs): return frozenset({"open_group"})
    def resolve_recipients(self, **kwargs): return []
    def provision_membership(self, **kwargs): return MembershipSnapshot([])
    def validate_scope(self, **kwargs): return {}


@contextmanager
def _build():
    key = Fernet.generate_key().decode()
    with override_settings(MESSAGING_KEYRINGS={"deleted-app": [key]}, ROOT_URLCONF="django_core_micha.api_urls"):
        register_messaging_app("deleted-app")
        app = MessagingApp.objects.create(app_key="deleted-app", keyset_id="test")
        scope = MessagingScope.objects.create(app=app, kind="global")
        names = {"ann": ("Ann", "Alpha"), "bea": ("Bea", "Bravo"), "carl": ("Carl", "Charlie")}
        users = {
            name: User.objects.create_user(username=name, email=f"{name}@example.test", first_name=first, last_name=last)
            for name, (first, last) in names.items()
        }
        policy = Policy()
        register_messaging_policy(app.app_key, policy)
        try:
            yield app, scope, users
        finally:
            unregister_messaging_policy(app.app_key)


@pytest.fixture
def domain(db):
    with _build() as built:
        yield built


@pytest.fixture
def domain_transactional(transactional_db):
    with _build() as built:
        yield built


def _api(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def _direct_with_history(domain):
    app, scope, users = domain
    chat = open_direct(actor=users["ann"], target=users["bea"], app=app, scope=scope)
    own, _ = send_message(actor=users["ann"], conversation=chat, body="from ann")
    theirs, _ = send_message(actor=users["bea"], conversation=chat, body="from bea", reply_to=own)
    poll, _ = create_poll(actor=users["bea"], conversation=chat, question="Lunch?", options=["yes", "no"])
    return chat, own, theirs, poll


def test_history_stays_readable_and_the_name_is_nowhere(domain):
    _, _, users = domain
    chat, own, theirs, poll = _direct_with_history(domain)
    users["bea"].delete()

    client = _api(users["ann"])
    messages = client.get(f"/messaging/conversations/{chat.id}/messages/?include_replies=true")
    detail = client.get(f"/messaging/conversations/{chat.id}/")
    listed = client.get("/messaging/conversations/")

    assert messages.status_code == detail.status_code == listed.status_code == 200
    rows = {row["id"]: row for row in messages.json()["results"]}
    assert rows[str(own.id)]["body"] == "from ann" and "sender_deleted" not in rows[str(own.id)]
    answer = rows[str(theirs.id)]
    assert answer["body"] == "from bea"
    assert (answer["sender"], answer["sender_id"], answer["sender_deleted"]) == (None, None, True)
    assert rows[str(poll.message_id)]["sender_deleted"] is True
    assert detail.json()["other_user"] is None and detail.json()["other_user_id"] is None
    assert detail.json()["other_user_deleted"] is True
    assert [c["other_user_deleted"] for c in listed.json()["results"]] == [True]
    assert detail.json()["can_post"] is False and detail.json()["last_message"]["sender_deleted"] is True
    assert str(own.id) == rows[str(theirs.id)]["quote"]["id"]
    for text in (json.dumps(messages.json()), json.dumps(detail.json()), json.dumps(listed.json())):
        assert "Bea" not in text and "Bravo" not in text and "bea@example.test" not in text


def test_nobody_can_write_react_or_vote_in_it_but_read_state_still_works(domain):
    _, _, users = domain
    chat, own, theirs, poll = _direct_with_history(domain)
    users["bea"].delete()
    client = _api(users["ann"])

    sent = client.post(f"/messaging/conversations/{chat.id}/messages/", {"body": "anyone?"}, format="json")
    reacted = client.post(f"/messaging/messages/{theirs.id}/reactions/", {"emoji": "x"}, format="json")
    voted = client.post(f"/messaging/polls/{poll.id}/vote/", {"option_ids": [str(poll.options.first().id)]}, format="json")
    asked = client.post(f"/messaging/conversations/{chat.id}/polls/", {"question": "Q", "options": ["a", "b"]}, format="json")

    for refused in (sent, reacted, voted, asked):
        assert refused.status_code == 403
        assert refused.json() == {"code": "Messaging.ACCOUNT_DELETED"}
    assert Message.objects.filter(conversation=chat).count() == 3
    assert client.post(f"/messaging/conversations/{chat.id}/read/").status_code == 204
    assert client.post(f"/messaging/conversations/{chat.id}/archive/", {"archived": True}, format="json").status_code == 204
    assert client.post(f"/messaging/conversations/{chat.id}/preferences/", {"muted": True}, format="json").status_code == 200
    edited = client.patch(f"/messaging/messages/{own.id}/", {"body": "edited"}, format="json")
    assert (edited.status_code, edited.json()) == (403, {"code": "Messaging.ACCOUNT_DELETED"})
    stored = Message.objects.get(pk=own.pk).body  # ciphertext: the field never decrypts on load
    assert decrypt_text(app_key=chat.app.app_key, value=stored) == "from ann"
    assert client.delete(f"/messaging/messages/{own.id}/").status_code == 204


def test_in_groups_the_messages_stay_without_the_name(domain):
    app, scope, users = domain
    group = create_conversation(actor=users["ann"], app=app, scope=scope, kind="group", participant_users=[users["bea"], users["carl"]])
    first, _ = send_message(actor=users["bea"], conversation=group, body="group hello")
    users["bea"].delete()

    client = _api(users["carl"])
    messages = client.get(f"/messaging/conversations/{group.id}/messages/")
    assert Conversation.objects.filter(pk=group.pk).exists()
    [row] = messages.json()["results"]
    assert row["body"] == "group hello" and row["sender"] is None and row["sender_deleted"] is True
    assert "Bravo" not in json.dumps(messages.json())
    assert "other_user_deleted" not in client.get(f"/messaging/conversations/{group.id}/").json()
    assert client.post(f"/messaging/conversations/{group.id}/messages/", {"body": "still talking"}, format="json").status_code == 201


def test_when_both_accounts_are_deleted_the_chat_goes_with_its_messages(domain):
    chat, *_ = _direct_with_history(domain)
    _, _, users = domain

    users["ann"].delete()
    assert Conversation.objects.filter(pk=chat.pk).exists()  # one person is left
    users["bea"].delete()

    assert not Conversation.objects.filter(pk=chat.pk).exists()
    assert not Message.objects.filter(conversation_id=chat.pk).exists()


def test_both_accounts_deleted_in_one_operation_delete_the_chat(domain):
    chat, *_ = _direct_with_history(domain)
    _, _, users = domain

    User.objects.filter(pk__in=[users["ann"].pk, users["bea"].pk]).delete()

    assert not Conversation.objects.filter(pk=chat.pk).exists()


@pytest.mark.parametrize("together", [False, True], ids=["one_after_the_other", "in_one_operation"])
def test_the_files_of_a_chat_nobody_is_left_in_are_removed_after_the_commit(
    domain, django_capture_on_commit_callbacks, tmp_path, together
):
    app, scope, users = domain
    with override_settings(MEDIA_ROOT=tmp_path):
        def with_picture(chat):
            message, _ = send_message(actor=users["ann"], conversation=chat, body="a picture")
            raw = BytesIO()
            Image.new("RGB", (8, 6), "red").save(raw, format="PNG")
            upload = SimpleUploadedFile("pic.png", raw.getvalue(), content_type="image/png")
            attachment = create_attachment(message=message, upload=upload, order=0)
            return [decrypt_text(app_key=app.app_key, value=key) for key in (attachment.blob_key, attachment.thumbnail_key)]

        doomed = with_picture(open_direct(actor=users["ann"], target=users["bea"], app=app, scope=scope))
        kept = with_picture(open_direct(actor=users["ann"], target=users["carl"], app=app, scope=scope))

        with django_capture_on_commit_callbacks(execute=True):
            if together:
                User.objects.filter(pk__in=[users["ann"].pk, users["bea"].pk]).delete()
            else:
                users["bea"].delete()
                assert all(default_storage.exists(name) for name in doomed)  # one person is left
                users["ann"].delete()
            assert all(default_storage.exists(name) for name in doomed)  # not before the commit

        assert not any(default_storage.exists(name) for name in doomed)
        # The other chat lost one person only when ann went: its files stay.
        assert all(default_storage.exists(name) for name in kept)


def test_an_attachment_name_that_cannot_be_read_does_not_stop_the_deletion_of_the_second_account(
    domain, django_capture_on_commit_callbacks, tmp_path, caplog
):
    app, scope, users = domain
    with override_settings(MEDIA_ROOT=tmp_path):
        chat = open_direct(actor=users["ann"], target=users["bea"], app=app, scope=scope)
        message, _ = send_message(actor=users["ann"], conversation=chat, body="a picture")
        raw = BytesIO()
        Image.new("RGB", (8, 6), "red").save(raw, format="PNG")
        upload = SimpleUploadedFile("pic.png", raw.getvalue(), content_type="image/png")
        attachment = create_attachment(message=message, upload=upload, order=0)
        thumbnail = decrypt_text(app_key=app.app_key, value=attachment.thumbnail_key)
        # Written past the field, which would encrypt it: the name of the file is unreadable.
        MessageAttachment.objects.filter(pk=attachment.pk).update(blob_key="not a ciphertext")
        users["bea"].delete()

        with django_capture_on_commit_callbacks(execute=True):
            users["ann"].delete()  # must not raise

        assert not Conversation.objects.filter(pk=chat.pk).exists()
        assert not User.objects.filter(pk=users["ann"].pk).exists()
        assert not default_storage.exists(thumbnail)  # the readable one is still removed
        assert "Could not read the name of a messaging attachment blob" in caplog.text


def test_in_a_quote_and_in_the_latest_announcement_the_deleted_author_is_marked(domain):
    app, scope, users = domain
    group = create_conversation(actor=users["ann"], app=app, scope=scope, kind="group", participant_users=[users["bea"], users["carl"]])
    first, _ = send_message(actor=users["bea"], conversation=group, body="the question")
    send_message(actor=users["carl"], conversation=group, body="the answer", reply_to=first)
    send_message(actor=users["bea"], conversation=group, kind="announcement", title="News", body="Read this")
    users["bea"].delete()
    client = _api(users["carl"])

    rows = client.get(f"/messaging/conversations/{group.id}/messages/?include_replies=true").json()["results"]
    [answer] = [row for row in rows if row["body"] == "the answer"]
    latest = client.get(f"/messaging/conversations/{group.id}/").json()["latest_announcement"]

    assert answer["quote"]["sender"] is None and answer["quote"]["sender_id"] is None
    assert answer["quote"]["sender_deleted"] is True
    assert (latest["sender"], latest["sender_id"], latest["sender_deleted"]) == (None, None, True)
    assert "sender_deleted" not in answer  # the answer is by a person who is still there


def test_a_system_message_is_not_marked_as_written_by_a_deleted_account(domain):
    app, scope, users = domain
    group = create_conversation(actor=users["ann"], app=app, scope=scope, kind="group", participant_users=[users["bea"], users["carl"]])
    system = Message.objects.create(conversation=group, sender=None, kind="system", body="Welcome")
    hello, _ = send_message(actor=users["bea"], conversation=group, body="hello")
    users["bea"].delete()

    rows = _api(users["carl"]).get(f"/messaging/conversations/{group.id}/messages/").json()["results"]
    by_id = {row["id"]: row for row in rows}

    assert by_id[str(hello.id)]["sender_deleted"] is True
    assert str(system.id) in by_id and "sender_deleted" not in by_id[str(system.id)]
    assert by_id[str(system.id)]["sender"] is None


def test_in_the_chat_of_a_deleted_account_the_other_person_still_reads_a_thread_and_marks_it_read(domain):
    chat, own, theirs, _poll = _direct_with_history(domain)
    _, _, users = domain
    users["bea"].delete()
    client = _api(users["ann"])

    thread = client.get(f"/messaging/messages/{own.id}/thread/")
    marked = client.post(f"/messaging/messages/{own.id}/thread/read/")

    assert thread.status_code == 200
    assert [row["id"] for row in thread.json()["results"]] == [str(theirs.id)]
    assert marked.status_code == 200 and marked.json()["last_read_at"] is not None
    assert MessageThreadReceipt.objects.filter(root=own, user=users["ann"]).exists()


def test_a_chat_of_another_pair_is_not_touched(domain):
    app, scope, users = domain
    chat, *_ = _direct_with_history(domain)
    other = open_direct(actor=users["ann"], target=users["carl"], app=app, scope=scope)

    users["bea"].delete()

    assert Conversation.objects.filter(pk=other.pk, user_low__isnull=False, user_high__isnull=False).exists()
    assert not ConversationParticipant.objects.filter(conversation=chat, user__username="bea").exists()


def test_deleted_by_the_administration_is_the_same(domain, monkeypatch):
    _, _, users = domain
    chat, *_ = _direct_with_history(domain)
    admin = User.objects.create_user(username="admin", email="admin@example.test")
    monkeypatch.setattr("django_core_micha.auth.views.can_view_users_admin", lambda user, request=None: True)
    monkeypatch.setattr("django_core_micha.auth.views.can_act_on_user", lambda actor, target: True)

    request = APIRequestFactory().delete(f"/users/{users['bea'].pk}/")
    force_authenticate(request, user=admin)
    response = BaseUserViewSet.as_view({"delete": "destroy"})(request, pk=users["bea"].pk)

    assert response.status_code == 204
    chat.refresh_from_db()
    assert {chat.user_low_id, chat.user_high_id} == {None, users["ann"].pk}
    assert _api(users["ann"]).get(f"/messaging/conversations/{chat.id}/").json()["other_user_deleted"] is True


def test_a_new_account_of_the_same_address_starts_a_new_chat(domain):
    app, scope, users = domain
    old, *_ = _direct_with_history(domain)
    users["bea"].delete()

    again = User.objects.create_user(username="bea2", email="bea@example.test", first_name="Bea", last_name="Bravo")
    fresh = open_direct(actor=users["ann"], target=again, app=app, scope=scope)

    assert fresh.pk != old.pk
    assert not Message.objects.filter(conversation=fresh).exists()
    client = _api(users["ann"])
    assert client.get(f"/messaging/conversations/{old.id}/").json()["other_user_deleted"] is True
    assert "other_user_deleted" not in client.get(f"/messaging/conversations/{fresh.id}/").json()
    assert client.post(f"/messaging/conversations/{fresh.id}/messages/", {"body": "new start"}, format="json").status_code == 201


def test_two_chats_opened_at_the_same_moment_are_one(domain_transactional):
    app, scope, users = domain_transactional
    barrier = threading.Barrier(2)

    def open_it(actor, target):
        try:
            barrier.wait(timeout=10)
            return open_direct(actor=actor, target=target, app=app, scope=scope).pk
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(open_it, users["ann"], users["carl"])
        second = pool.submit(open_it, users["carl"], users["ann"])
        opened = {first.result(timeout=30), second.result(timeout=30)}

    assert len(opened) == 1
    assert Conversation.objects.filter(kind="direct", user_low__isnull=False, user_high__isnull=False).count() == 1
