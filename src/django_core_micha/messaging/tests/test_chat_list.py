from datetime import datetime, timedelta, timezone as dt_timezone
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from django_core_micha.messaging.crypto import register_messaging_app
from django_core_micha.messaging.models import (Conversation, ConversationParticipant, Message, MessagingApp,
                                                 MessagingScope, Poll, PollOption)
from django_core_micha.messaging.notifications import register_messaging_notification_type
from django_core_micha.messaging.policy import MembershipSnapshot, register_messaging_policy, unregister_messaging_policy
from django_core_micha.messaging.services import set_conversations_archived
from django_core_micha.notifications.models import Notification

APP = "list-app"
LISTING, UNREAD = "messaging-conversations", "messaging-unread-count"
ROW_KEYS = {"id", "app_key", "scope_id", "kind", "title", "last_message_at", "last_message", "created_at", "external_key",
            "archived_at", "muted", "email_enabled", "push_enabled", "other_user_id", "other_user"}


class Policy:
    """Needs no database for its answers, so every query counted below is the core's own."""
    def __init__(self): self.refused, self.single_calls, self.recipients = set(), 0, []
    def can_open_direct(self, **kwargs): return True
    def can_view_conversation(self, **kwargs):
        self.single_calls += 1
        kwargs["conversation"].scope.kind  # an app reads the scope; it must come loaded
        return kwargs["conversation"].pk not in self.refused
    def can_post(self, **kwargs): return True
    def moderation_rights(self, **kwargs): return frozenset()
    def resolve_recipients(self, **kwargs): return self.recipients
    def provision_membership(self, **kwargs): return MembershipSnapshot([])
    def validate_scope(self, **kwargs): return {}


class BatchPolicy(Policy):
    def __init__(self): super().__init__(); self.batches, self.extra = [], []
    def viewable_conversation_ids(self, *, actor, conversations):
        self.batches.append(len(conversations))
        [c.scope.kind for c in conversations]  # an app reads the scope; it must come loaded
        return [c.pk for c in conversations if c.pk not in self.refused] + list(self.extra)


@pytest.fixture
def d(db, settings, monkeypatch, django_capture_on_commit_callbacks):
    settings.ROOT_URLCONF = "django_core_micha.api_urls"
    frames = []
    monkeypatch.setattr("django_core_micha.messaging.realtime.push_to_users", lambda users, frame: frames.append(([u.pk for u in users], frame)))
    with override_settings(MESSAGING_KEYRINGS={APP: [Fernet.generate_key().decode()]}):
        register_messaging_app(APP)
        app = MessagingApp.objects.create(app_key=APP, keyset_id="test")
        scope = MessagingScope.objects.create(app=app, kind="global")
        users = {name: get_user_model().objects.create_user(username=name, first_name=name.title(), last_name="L") for name in ("me", "ann", "bob", "cy")}
        policy = Policy(); policy.recipients = list(users.values())
        register_messaging_policy(APP, policy)
        yield SimpleNamespace(app=app, scope=scope, users=users, policy=policy, frames=frames, chats=[], capture=django_capture_on_commit_callbacks)
    unregister_messaging_policy(APP)


def client_for(user):
    client = APIClient(); client.force_authenticate(user)
    return client


def use(d, policy):
    unregister_messaging_policy(APP); policy.recipients = d.policy.recipients
    register_messaging_policy(APP, policy); d.policy = policy


def chat(d, members, kind="group", **fields):
    conversation = Conversation.objects.create(app=d.app, scope=d.scope, kind=kind, **fields)
    for member in members:
        ConversationParticipant.objects.create(conversation=conversation, user=member)
    return conversation


def say(conversation, sender, body="hi", **fields):
    message = Message.objects.create(conversation=conversation, sender=sender, body=body, **fields)
    Conversation.objects.filter(pk=conversation.pk).update(last_message_at=message.created_at)
    return message


def grow(d, total):
    """Chats of `me`, up to `total`: group chats with a text, a long text or a poll as the last message,
    direct chats with a counterpart, chats whose last message has no sender, and empty chats."""
    me, ann, bob = d.users["me"], d.users["ann"], d.users["bob"]
    while len(d.chats) < total:
        number = len(d.chats)
        if number % 5 == 2:
            other = get_user_model().objects.create_user(username=f"cp{number}", first_name=f"Cp{number}", last_name="L")
            conversation = Conversation.objects.create(app=d.app, scope=d.scope, kind="direct", user_low=me, user_high=other)
            for user in (me, other): ConversationParticipant.objects.create(conversation=conversation, user=user)
            say(conversation, other)
        else:
            conversation = chat(d, [me, ann, bob])
            if number % 5 == 0: say(conversation, ann)
            elif number % 5 == 1: say(conversation, bob, body="x" * 300)
            elif number % 5 == 3:
                poll = Poll.objects.create(message=say(conversation, ann, body=None, kind="poll"), question="Lunch?", created_by=ann)
                PollOption.objects.bulk_create([PollOption(poll=poll, text=text, order=i) for i, text in enumerate("ab")])
            elif number % 10 == 4: say(conversation, None, body="joined", kind="system")
        d.chats.append(conversation)


def listed(client, **params):
    response = client.get(reverse(LISTING), params)
    assert response.status_code == 200, response.data
    return response.data


def count(client, path, **params):
    with CaptureQueriesContext(connection) as captured:
        response = client.get(path, params)
    assert response.status_code == 200
    return len(captured.captured_queries), response


@pytest.mark.django_db
def test_a_chat_is_put_away_and_brought_back_and_the_live_update_says_which(d):
    me, ann = d.users["me"], d.users["ann"]
    conversation = chat(d, [me, ann]); say(conversation, ann)
    client, archive = client_for(me), reverse("messaging-archive", kwargs={"conversation_id": conversation.id})
    states = lambda: [frame["archived"] for users, frame in d.frames if frame["type"] == "conversation_archived"]

    with d.capture(execute=True):
        assert client.post(archive, {}, format="json").status_code == 204
    assert ConversationParticipant.objects.get(conversation=conversation, user=me).archived_at is not None
    assert [row["id"] for row in listed(client)["results"]] == []
    assert [row["id"] for row in listed(client, include_archived="true")["results"]] == [str(conversation.id)]
    assert states() == [True]
    assert [(users, frame["conversation_id"]) for users, frame in d.frames if frame["type"] == "conversation_archived"] == [([me.pk], str(conversation.id))]

    with d.capture(execute=True):
        assert client.post(archive, {"archived": False}, format="json").status_code == 204
    assert ConversationParticipant.objects.get(conversation=conversation, user=me).archived_at is None
    assert [row["id"] for row in listed(client)["results"]] == [str(conversation.id)]
    assert states() == [True, False]
    assert ConversationParticipant.objects.get(conversation=conversation, user=ann).archived_at is None


@pytest.mark.django_db
def test_a_new_message_brings_a_chat_back_for_everybody_but_its_author(d):
    me, ann, bob = d.users["me"], d.users["ann"], d.users["bob"]
    conversation = chat(d, [me, ann, bob])
    ConversationParticipant.objects.filter(conversation=conversation).update(archived_at=timezone.now())

    response = client_for(me).post(reverse("messaging-messages", kwargs={"conversation_id": conversation.id}), {"body": "back"}, format="json")

    assert response.status_code == 201
    rows = {row.user.username: row.archived_at for row in ConversationParticipant.objects.filter(conversation=conversation).select_related("user")}
    assert rows["me"] is not None and rows["ann"] is None and rows["bob"] is None


@pytest.mark.django_db
def test_the_app_puts_chats_away_for_all_their_people_at_once_without_a_notice(d):
    me, ann, bob, cy = (d.users[name] for name in ("me", "ann", "bob", "cy"))
    register_messaging_notification_type(APP)
    first, second, untouched = chat(d, [me, ann, bob, cy]), chat(d, [ann, bob]), chat(d, [me, ann])
    ConversationParticipant.objects.filter(conversation=first, user=cy).update(removed_at=timezone.now())
    archived = lambda conversation: {row.user.username: row.archived_at is not None for row in ConversationParticipant.objects.filter(conversation=conversation).select_related("user")}
    frames = lambda: sorted((frame["conversation_id"], tuple(sorted(users)), frame["archived"]) for users, frame in d.frames if frame["type"] == "conversation_archived")

    with d.capture(execute=True):
        set_conversations_archived(conversations=[first, second])
    assert archived(first) == {"me": True, "ann": True, "bob": True, "cy": False}
    assert archived(second) == {"ann": True, "bob": True} and archived(untouched) == {"me": False, "ann": False}
    assert frames() == sorted([(str(first.id), tuple(sorted((me.pk, ann.pk, bob.pk))), True), (str(second.id), tuple(sorted((ann.pk, bob.pk))), True)])
    assert not Notification.objects.exists()

    d.frames.clear()
    with d.capture(execute=True):
        set_conversations_archived(conversations=[first, second], archived=False)
    assert archived(first) == {"me": False, "ann": False, "bob": False, "cy": False} and archived(second) == {"ann": False, "bob": False}
    assert frames() == sorted([(str(first.id), tuple(sorted((me.pk, ann.pk, bob.pk))), False), (str(second.id), tuple(sorted((ann.pk, bob.pk))), False)])
    assert not Notification.objects.exists()


@pytest.mark.django_db
def test_putting_chats_away_tells_muted_people_too_and_only_those_the_app_names(d, django_assert_num_queries):
    me, ann, bob = d.users["me"], d.users["ann"], d.users["bob"]
    conversation = chat(d, [me, ann, bob])
    ConversationParticipant.objects.filter(conversation=conversation, user=me).update(muted=True)
    d.policy.recipients = [me, ann]  # bob is a live person the app does not name
    frames = lambda: sorted((tuple(sorted(users)), frame["archived"]) for users, frame in d.frames if frame["type"] == "conversation_archived")

    with d.capture(execute=True):
        changed = set_conversations_archived(conversations=[conversation, conversation])
    assert changed == 3 and frames() == [(tuple(sorted((me.pk, ann.pk))), True)]
    assert all(row.archived_at is not None for row in ConversationParticipant.objects.filter(conversation=conversation))

    # A row that left is not touched again; nothing at all happens for an empty input.
    ConversationParticipant.objects.filter(conversation=conversation, user=bob).update(removed_at=timezone.now())
    d.frames.clear()
    with d.capture(execute=True):
        assert set_conversations_archived(conversations=[conversation], archived=False) == 2
    assert ConversationParticipant.objects.get(conversation=conversation, user=bob).archived_at is not None
    assert frames() == [(tuple(sorted((me.pk, ann.pk))), False)]
    with django_assert_num_queries(0):
        assert set_conversations_archived(conversations=[]) == 0


@pytest.mark.django_db
def test_unread_numbers_count_only_chats_the_person_may_read(d):
    me, ann = d.users["me"], d.users["ann"]
    visible, refused = chat(d, [me, ann]), chat(d, [me, ann])
    for conversation in (visible, refused): say(conversation, ann)
    d.policy.refused = {refused.pk}

    assert client_for(me).get(reverse(UNREAD)).data == {"unread_count": 1, "by_conversation": {str(visible.id): 1}}


@pytest.mark.django_db
def test_unread_numbers_can_leave_out_muted_and_put_away_chats(d):
    me, ann = d.users["me"], d.users["ann"]
    plain, muted, away, read, left = (chat(d, [me, ann]) for _ in range(5))
    for _ in range(3): say(plain, ann)
    say(plain, None, body="joined", kind="system")  # no sender: still unread
    deleted = say(plain, ann)
    Message.objects.filter(pk=deleted.pk).update(deleted_at=timezone.now(), body=None)
    say(plain, me)  # one's own
    for _ in range(2): say(muted, ann)
    ConversationParticipant.objects.filter(conversation=muted, user=me).update(muted=True)
    messages = [say(away, ann) for _ in range(6)]
    start = timezone.now() - timedelta(minutes=1)  # distinct times: a coarse clock can repeat them
    for offset, message in enumerate(messages):
        Message.objects.filter(pk=message.pk).update(created_at=start + timedelta(seconds=offset))
    ConversationParticipant.objects.filter(conversation=away, user=me).update(archived_at=timezone.now(), last_read_at=start + timedelta(seconds=2))
    for _ in range(2): say(read, ann)
    ConversationParticipant.objects.filter(conversation=read, user=me).update(last_read_at=timezone.now())
    for _ in range(2): say(left, ann)
    ConversationParticipant.objects.filter(conversation=left, user=me).update(removed_at=timezone.now())
    client = client_for(me)
    ids = {name: str(conversation.id) for name, conversation in (("plain", plain), ("muted", muted), ("away", away))}
    expect = lambda total, **named: {"unread_count": total, "by_conversation": {ids[name]: number for name, number in named.items()}}

    assert client.get(reverse(UNREAD)).data == expect(9, plain=4, muted=2, away=3)
    assert client.get(reverse(UNREAD), {"exclude_muted": "false", "exclude_archived": "false"}).data == expect(9, plain=4, muted=2, away=3)
    assert client.get(reverse(UNREAD), {"exclude_muted": "true"}).data == expect(7, plain=4, away=3)
    assert client.get(reverse(UNREAD), {"exclude_archived": "true"}).data == expect(6, plain=4, muted=2)
    assert client.get(reverse(UNREAD), {"exclude_muted": "true", "exclude_archived": "true"}).data == expect(4, plain=4)
    assert client.post(reverse("messaging-read", kwargs={"conversation_id": plain.id}), {}, format="json").status_code == 204
    assert client.get(reverse(UNREAD)).data == expect(5, muted=2, away=3)


@pytest.mark.django_db
def test_list_rows_keep_their_fields_and_add_the_name_of_the_other_person(d):
    grow(d, 10)
    rows = {row["id"]: row for row in listed(client_for(d.users["me"]))["results"]}
    assert set(rows) == {str(c.id) for c in d.chats} and all(set(row) == ROW_KEYS for row in rows.values())

    direct = rows[str(d.chats[2].id)]
    assert direct["other_user"] == {"id": direct["other_user_id"], "display_name": "Cp2 L"} and direct["last_message"]["sender"]["display_name"] == "Cp2 L"
    poll, system, empty, text = (rows[str(d.chats[i].id)] for i in (3, 4, 9, 0))
    assert poll["last_message"]["kind"] == "poll" and poll["last_message"]["excerpt"] == "Lunch?"
    assert system["last_message"]["sender"] is None and system["last_message"]["sender_id"] is None and system["last_message"]["excerpt"] == "joined"
    assert empty["last_message"] is None and empty["last_message_at"] is None
    assert text["other_user"] is None and text["last_message"]["sender"] == {"id": d.users["ann"].pk, "display_name": "Ann L"}
    assert set(text["last_message"]) == {"id", "sender_id", "sender", "kind", "excerpt", "created_at"}
    assert len(rows[str(d.chats[1].id)]["last_message"]["excerpt"]) == 140


@pytest.mark.django_db
def test_the_number_of_database_calls_is_the_same_for_one_sixty_and_many_chats(d):
    client, ann = client_for(d.users["me"]), d.users["ann"]
    grow(d, 1)
    for _ in range(4): say(d.chats[0], ann)
    paths = {"list": reverse(LISTING), "unread": reverse(UNREAD), "messages": reverse("messaging-messages", kwargs={"conversation_id": d.chats[0].id})}
    measure = lambda: {name: count(client, path)[0] for name, path in paths.items()}
    measure()  # warm-up: one-time caches must not count
    one = measure()
    grow(d, 60)
    sixty = measure()
    assert count(client, paths["list"])[1].data["next_cursor"] is None and len(listed(client)["results"]) == 60
    grow(d, 130)
    many = measure()
    cursor = listed(client)["next_cursor"]

    assert one["list"] > 0 and one["unread"] > 0 and one["messages"] > 0
    assert sixty == one and many == one
    assert count(client, paths["list"], cursor=cursor)[0] == one["list"]


@pytest.mark.django_db
def test_the_number_of_database_calls_is_the_same_when_many_messages_are_added_to_the_chats(d):
    client, ann = client_for(d.users["me"]), d.users["ann"]
    grow(d, 20)
    paths = {"list": reverse(LISTING), "unread": reverse(UNREAD)}
    measure = lambda: {name: count(client, path)[0] for name, path in paths.items()}
    measure()  # warm-up: one-time caches must not count
    before = measure()
    start = timezone.now() - timedelta(days=1)
    Message.objects.bulk_create([
        Message(conversation=conversation, sender=ann, body=f"more {number}", created_at=start + timedelta(seconds=number))
        for conversation in d.chats for number in range(15)])
    after = measure()

    assert before["list"] > 0 and before["unread"] > 0
    assert after == before
    assert client.get(paths["unread"]).data["unread_count"] >= 15 * len(d.chats)


@pytest.mark.django_db
def test_more_than_a_hundred_chats_come_in_pages_in_the_documented_order(d):
    me = d.users["me"]
    base = timezone.now() - timedelta(days=30)
    chats = [chat(d, [me]) for _ in range(130)]
    for number, conversation in enumerate(chats):
        conversation.created_at = base + timedelta(minutes=number)
        # ten chats without a message; the others share five times, so ties meet the page borders
        conversation.last_message_at = None if number % 13 == 0 else base + timedelta(days=number % 5)
    Conversation.objects.bulk_update(chats, ["created_at", "last_message_at"])
    epoch = datetime.min.replace(tzinfo=dt_timezone.utc)
    expected = [str(c.id) for c in sorted(sorted(chats, key=lambda c: c.created_at, reverse=True),
                                          key=lambda c: (c.last_message_at is None, c.last_message_at or epoch), reverse=True)]
    client = client_for(me)

    first = listed(client)
    assert set(first) == {"results", "next_cursor"} and [row["id"] for row in first["results"]] == expected[:100] and first["next_cursor"]
    second = listed(client, cursor=first["next_cursor"])
    assert [row["id"] for row in second["results"]] == expected[100:] and second["next_cursor"] is None

    walked, cursor = [], None
    while True:
        page = listed(client, limit=40, **({"cursor": cursor} if cursor else {}))
        walked += [row["id"] for row in page["results"]]
        cursor = page["next_cursor"]
        if not cursor: break
    assert walked == expected
    # A chat already read moves to the front by a new message: it is not listed again on the next page.
    Conversation.objects.filter(pk=expected[50]).update(last_message_at=timezone.now())
    assert [row["id"] for row in listed(client, cursor=first["next_cursor"])["results"]] == expected[100:]
    for bad in ("0", "101", "x"):
        assert client.get(reverse(LISTING), {"limit": bad}).status_code == 400
    assert client.get(reverse(LISTING), {"cursor": "garbage"}).status_code == 400


@pytest.mark.django_db
def test_the_app_can_answer_which_chats_are_viewable_for_a_whole_page_at_once(d):
    me, ann = d.users["me"], d.users["ann"]
    # The direct chat of two other people is created first, so it is the oldest chat of `me` in the order.
    pair = Conversation.objects.create(app=d.app, scope=d.scope, kind="direct", user_low=ann, user_high=d.users["bob"])
    for user in (ann, d.users["bob"], me): ConversationParticipant.objects.create(conversation=pair, user=user)  # me: wrongly provisioned
    chats = [chat(d, [me]) for _ in range(130)]
    foreign = chat(d, [ann])
    client = client_for(me)

    def walk(**params):
        first = listed(client, **params)
        second = listed(client, cursor=first["next_cursor"], **params)
        assert second["next_cursor"] is None
        return first, second

    # Without the batch form the app is asked chat by chat, as today; the direct chat is closed in the core.
    first, second = walk()
    plain = [row["id"] for row in first["results"] + second["results"]]
    assert len(first["results"]) == 100 and len(plain) == len(set(plain)) == 130 and str(pair.id) not in plain
    assert d.policy.single_calls >= 130

    batch = BatchPolicy(); use(d, batch)
    batch.refused = {c.pk for c in chats[::13]}  # ten chats the app does not let through
    batch.extra = [foreign.pk, pair.pk]  # the answer can only narrow what it was given
    first, second = walk()
    shown = [row["id"] for row in first["results"] + second["results"]]

    assert len(first["results"]) == 100 and len(second["results"]) == 20  # a page stays full although the app refused some
    assert batch.single_calls == 0 and len(batch.batches) == 3 and batch.batches[:2] == [101, 29]  # once per round, not per chat
    assert len(shown) == len(set(shown)) == 130 - len(batch.refused)
    assert set(shown) == {str(c.id) for c in chats} - {str(pk) for pk in batch.refused}
    assert str(foreign.id) not in shown and str(pair.id) not in shown
