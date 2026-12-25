import json
import uuid
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from django_core_micha.messaging.crypto import register_messaging_app
from django_core_micha.messaging.history import cursor_for, decode_cursor
from django_core_micha.messaging.models import (Conversation, ConversationParticipant, Message, MessageAttachment,
                                                 MessageReaction, MessagingApp, MessagingScope, Poll, PollOption, PollVote)
from django_core_micha.messaging.policy import MembershipSnapshot, register_messaging_policy, unregister_messaging_policy
from django_core_micha.messaging.serializers import CONVERSATION_EXCERPT_LENGTH, serialize_message

THUMB, PARTY = "\U0001F44D", "\U0001F389"


class Policy:
    recipients = []
    def can_open_direct(self, **kwargs): return True
    def can_view_conversation(self, **kwargs): return True
    def can_post(self, **kwargs): return True
    def moderation_rights(self, **kwargs): return frozenset()
    def resolve_recipients(self, **kwargs): return self.recipients
    def provision_membership(self, **kwargs): return MembershipSnapshot([])
    def validate_scope(self, **kwargs): return {}


@pytest.fixture
def domain(db, settings):
    settings.ROOT_URLCONF = "django_core_micha.api_urls"
    key = Fernet.generate_key().decode()
    with override_settings(MESSAGING_KEYRINGS={"history-app": [key]}):
        register_messaging_app("history-app")
        app = MessagingApp.objects.create(app_key="history-app", keyset_id="test")
        scope = MessagingScope.objects.create(app=app, kind="global")
        conversation = Conversation.objects.create(app=app, scope=scope, kind="group")
        users = {}
        for name, first, last in (("alice", "Alice", "Ant"), ("bob", "Bob", "Bee"), ("carol", "Carol", "Cat")):
            users[name] = get_user_model().objects.create_user(username=name, first_name=first, last_name=last)
            ConversationParticipant.objects.create(conversation=conversation, user=users[name])
        policy = Policy(); policy.recipients = list(users.values())
        register_messaging_policy(app.app_key, policy)
        yield conversation, users
    unregister_messaging_policy("history-app")


def client_for(user):
    client = APIClient(); client.force_authenticate(user)
    return client


def url(conversation):
    return f"/messaging/conversations/{conversation.id}/messages/"


def ordered_ids(conversation, replies=False):
    rows = Message.objects.filter(conversation=conversation)
    rows = rows if replies else rows.filter(reply_to__isnull=True)
    return [str(pk) for pk in rows.order_by("created_at", "id").values_list("id", flat=True)]


def seed(conversation, sender, count, times=None):
    """`count` messages, one second apart (or at `times`), written two days ago."""
    base = timezone.now() - timedelta(days=2)
    rows = [Message.objects.create(conversation=conversation, sender=sender, body=f"m{i}") for i in range(count)]
    for index, row in enumerate(rows):
        row.created_at = times[index] if times else base + timedelta(seconds=index)
    Message.objects.bulk_update(rows, ["created_at"])
    return rows


def make(conversation, sender, at, **fields):
    row = Message.objects.create(conversation=conversation, sender=sender, **fields)
    Message.objects.filter(pk=row.pk).update(created_at=at)
    row.created_at = at  # so `cursor_for(row)` names the stored position
    return row


def get(client, conversation, **params):
    return client.get(url(conversation), {key: "true" if value is True else value for key, value in params.items()})


def page(client, conversation, **params):
    response = get(client, conversation, **params)
    assert response.status_code == 200, response.data
    return response.data


def ids(data):
    return [row["id"] for row in data["results"]]


def position(cursor):
    """What a cursor points at. The signed string also carries the second it was signed in."""
    return decode_cursor(cursor)


def read_back(client, conversation, limit, **extra):
    """Pages from the newest backwards (newest page first), each page in order of time."""
    data = page(client, conversation, latest=True, limit=limit, **extra)
    pages = [ids(data)]
    while data["has_older"]:
        assert data["older_cursor"]
        data = page(client, conversation, before=data["older_cursor"], limit=limit, **extra)
        pages.append(ids(data))
    assert data["older_cursor"] is None
    return [item for one in reversed(pages) for item in one]


def read_forward(client, conversation, limit, **extra):
    first = page(client, conversation, limit=limit, **extra)
    collected, cursor = ids(first), first["next_cursor"]
    while cursor:
        data = page(client, conversation, after=cursor, limit=limit, **extra)
        collected += ids(data)
        cursor = data["newer_cursor"] if data["has_newer"] else None
    return collected


@pytest.mark.django_db
def test_listing_without_new_parameters_is_unchanged(domain):
    conversation, users = domain
    seed(conversation, users["alice"], 60)
    expected = ordered_ids(conversation)
    make(conversation, users["bob"], timezone.now(), body="an answer", reply_to=Message.objects.get(pk=expected[0]))
    client = client_for(users["bob"])

    first = client.get(url(conversation))
    assert set(first.data) == {"results", "next_cursor"}
    assert ids(first.data) == expected[:50] and first.data["next_cursor"]
    second = client.get(url(conversation), {"cursor": first.data["next_cursor"]})
    assert ids(second.data) == expected[50:] and second.data["next_cursor"] is None
    assert len(client.get(url(conversation), {"limit": 100}).data["results"]) == 60
    assert client.get(url(conversation), {"limit": 101}).status_code == 400
    assert all(row["quote"] is None for row in first.data["results"])


@pytest.mark.django_db
@pytest.mark.parametrize("count", [0, 1, 50, 51, 500])
def test_latest_opens_at_the_end_and_reads_back_without_gaps(domain, count):
    conversation, users = domain
    seed(conversation, users["alice"], count)
    expected = ordered_ids(conversation)
    client = client_for(users["bob"])

    data = page(client, conversation, latest=True)

    assert set(data) == {"results", "older_cursor", "newer_cursor", "has_older", "has_newer"}
    assert ids(data) == expected[-50:]
    assert data["has_older"] is (count > 50) and data["has_newer"] is False
    assert (data["older_cursor"] is None) == (count <= 50)
    assert (data["newer_cursor"] is not None) == (count > 0)
    assert read_back(client, conversation, 50) == expected


@pytest.mark.django_db
def test_messages_with_the_same_time_are_neither_skipped_nor_repeated(domain):
    conversation, users = domain
    base = timezone.now() - timedelta(days=1)
    seed(conversation, users["alice"], 30, times=[base + timedelta(seconds=i // 10) for i in range(30)])
    expected = ordered_ids(conversation)
    assert len(set(Message.objects.filter(conversation=conversation).values_list("created_at", flat=True))) == 3
    client = client_for(users["bob"])

    for limit in (3, 7, 10):
        assert read_back(client, conversation, limit) == expected
        assert read_forward(client, conversation, limit) == expected
    # The message in the middle of a block of equal times, with its surroundings.
    assert ids(page(client, conversation, around=expected[15], limit=7)) == expected[12:19]


@pytest.mark.django_db
def test_new_messages_arriving_between_pages_change_nothing_already_read(domain):
    conversation, users = domain
    seed(conversation, users["alice"], 120)
    original = ordered_ids(conversation)
    client = client_for(users["bob"])
    newest = page(client, conversation, latest=True)
    assert ids(newest) == original[-50:]

    arrivals = [client_for(users["alice"]).post(url(conversation), {"body": f"new{i}"}, format="json").data["id"] for i in range(3)]
    # Distinct times: posted back to back, a coarse clock would tie them and order them by their random ids.
    stamp = timezone.now()
    for index, arrival in enumerate(arrivals):
        Message.objects.filter(pk=arrival).update(created_at=stamp + timedelta(seconds=index))

    older = page(client, conversation, before=newest["older_cursor"])
    assert ids(older) == original[-100:-50] and older["has_older"] is True and older["has_newer"] is True
    rest = page(client, conversation, before=older["older_cursor"])
    assert ids(rest) == original[:20] and rest["has_older"] is False and rest["older_cursor"] is None
    fresh = page(client, conversation, after=newest["newer_cursor"])
    assert ids(fresh) == arrivals and fresh["has_newer"] is False and fresh["has_older"] is True
    assert fresh["newer_cursor"]
    again = page(client, conversation, after=fresh["newer_cursor"])
    assert again["results"] == [] and again["has_newer"] is False
    assert position(again["newer_cursor"]) == position(fresh["newer_cursor"])
    assert (again["older_cursor"] is None) == (again["has_older"] is False)


@pytest.mark.django_db
def test_a_new_message_with_the_time_of_the_cursor_is_ordered_by_its_id(domain):
    conversation, users = domain
    seed(conversation, users["alice"], 5)
    client = client_for(users["bob"])
    cursor = page(client, conversation, latest=True)["newer_cursor"]
    last = Message.objects.get(pk=ordered_ids(conversation)[-1])

    def twin(step):
        row = Message.objects.create(id=uuid.UUID(int=last.id.int + step), conversation=conversation, sender=users["alice"], body="twin")
        Message.objects.filter(pk=row.pk).update(created_at=last.created_at)
        return str(row.pk)

    greater, smaller = twin(1), twin(-1)

    assert ids(page(client, conversation, after=cursor)) == [greater]
    assert ids(page(client, conversation, before=cursor))[-1] == smaller
    assert str(last.id) not in ids(page(client, conversation, before=cursor))


@pytest.mark.django_db
def test_around_puts_the_message_in_the_middle_and_the_short_side_gives_its_share(domain):
    conversation, users = domain
    seed(conversation, users["alice"], 21)
    expected = ordered_ids(conversation)
    client = client_for(users["bob"])

    middle = page(client, conversation, around=expected[10], limit=5)
    assert ids(middle) == expected[8:13] and middle["has_older"] is True and middle["has_newer"] is True
    assert ids(page(client, conversation, before=middle["older_cursor"], limit=100)) == expected[:8]
    assert ids(page(client, conversation, after=middle["newer_cursor"], limit=100)) == expected[13:]

    first = page(client, conversation, around=expected[0], limit=5)
    assert ids(first) == expected[0:5] and first["has_older"] is False and first["older_cursor"] is None and first["has_newer"] is True
    last = page(client, conversation, around=expected[20], limit=5)
    assert ids(last) == expected[16:21] and last["has_newer"] is False and last["newer_cursor"] and last["has_older"] is True
    assert ids(page(client, conversation, around=expected[1], limit=5)) == expected[0:5]
    assert ids(page(client, conversation, around=expected[19], limit=5)) == expected[16:21]
    assert ids(page(client, conversation, around=expected[10], limit=1)) == [expected[10]]
    whole = page(client, conversation, around=expected[10], limit=50)
    assert ids(whole) == expected and whole["has_older"] is False and whole["has_newer"] is False
    assert whole["older_cursor"] is None and whole["newer_cursor"]


@pytest.mark.django_db
def test_position_parameters_exclude_each_other_and_wrong_input_is_refused(domain):
    conversation, users = domain
    seed(conversation, users["alice"], 3)
    expected = ordered_ids(conversation)
    client = client_for(users["bob"])
    cursor = page(client, conversation, latest=True)["newer_cursor"]
    other = Conversation.objects.create(app=conversation.app, scope=conversation.scope, kind="group")
    ConversationParticipant.objects.create(conversation=other, user=users["bob"])
    foreign = Message.objects.create(conversation=other, sender=users["bob"], body="elsewhere")
    answer = make(conversation, users["alice"], timezone.now(), body="answer", reply_to=Message.objects.get(pk=expected[0]))

    for params in ({"latest": "true", "before": cursor}, {"before": cursor, "after": cursor},
                   {"around": expected[1], "latest": "true"}, {"around": expected[1], "before": cursor}):
        assert client.get(url(conversation), params).status_code == 400, params
    for bad in ({"latest": "true", "limit": 0}, {"latest": "true", "limit": 101}, {"latest": "true", "limit": "x"},
                {"before": "garbage"}, {"after": "garbage"}):
        assert client.get(url(conversation), bad).status_code == 400, bad
    assert client.get(url(conversation), {"around": str(uuid.uuid4())}).status_code == 404
    assert client.get(url(conversation), {"around": str(foreign.id)}).status_code == 404
    assert client.get(url(conversation), {"around": str(answer.id)}).status_code == 400
    shown = page(client, conversation, around=str(answer.id), include_replies=True)
    assert str(answer.id) in ids(shown)


@pytest.mark.django_db
def test_answers_stand_in_the_course_of_the_chat_with_a_short_quote(domain):
    conversation, users = domain
    alice, bob = users["alice"], users["bob"]
    start, chain = timezone.now() - timedelta(days=1), []

    def add(sender, **fields):
        chain.append(make(conversation, sender, start + timedelta(minutes=len(chain)), **fields))
        return chain[-1]

    root1 = add(alice, body="First question")
    add(bob, body="Second")
    answer1 = add(bob, body="answer one", reply_to=root1)
    answer2 = add(alice, body="answer to an answer", reply_to=answer1)
    add(bob, body="Third")
    long_text = add(alice, body="x" * 300)
    answer3 = add(bob, body="to the long one", reply_to=long_text)
    poll_message = add(alice, kind="poll")
    poll = Poll.objects.create(message=poll_message, question="Lunch?", created_by=alice)
    PollOption.objects.bulk_create([PollOption(poll=poll, text=text, order=i) for i, text in enumerate("ab")])
    answer4 = add(bob, body="to the poll", reply_to=poll_message)
    announcement = add(alice, kind="announcement", title="Trip", body="Bring pencils")
    answer5 = add(bob, body="to the announcement", reply_to=announcement)
    system = add(None, kind="system", body="Welcome")
    answer6 = add(bob, body="to the system message", reply_to=system)
    doomed = add(bob, body="oops")
    answer7 = add(alice, body="to the doomed one", reply_to=doomed)
    client = client_for(alice)
    assert client.delete(f"/messaging/messages/{doomed.id}/").status_code == 403
    assert client_for(bob).delete(f"/messaging/messages/{doomed.id}/").status_code == 204

    without = page(client, conversation, latest=True, limit=100)
    assert ids(without) == [str(m.id) for m in chain if m.reply_to_id is None]
    with_answers = page(client, conversation, latest=True, limit=100, include_replies=True)
    assert ids(with_answers) == [str(m.id) for m in chain]
    assert ids(page(client, conversation, include_replies=True, limit=100)) == [str(m.id) for m in chain]
    rows = {row["id"]: row for row in with_answers["results"]}

    def person(user): return {"id": user.pk, "display_name": user.get_full_name()}
    def quote(message, sender, kind, excerpt): return {"id": str(message.id), "deleted": False, "sender_id": sender.pk if sender else None,
                                                       "sender": person(sender) if sender else None, "kind": kind, "excerpt": excerpt}

    assert rows[str(root1.id)]["quote"] is None
    assert rows[str(answer1.id)]["quote"] == quote(root1, alice, "chat", "First question")
    assert rows[str(answer1.id)]["reply_to_id"] == str(root1.id)
    assert rows[str(answer2.id)]["quote"] == quote(answer1, bob, "chat", "answer one")
    assert rows[str(answer3.id)]["quote"] == quote(long_text, alice, "chat", "x" * CONVERSATION_EXCERPT_LENGTH)
    assert len(rows[str(answer3.id)]["quote"]["excerpt"]) == CONVERSATION_EXCERPT_LENGTH
    assert rows[str(answer4.id)]["quote"] == quote(poll_message, alice, "poll", "Lunch?")
    assert rows[str(answer5.id)]["quote"] == quote(announcement, alice, "announcement", "Bring pencils")
    assert rows[str(answer6.id)]["quote"] == quote(system, None, "system", "Welcome")
    assert rows[str(answer7.id)]["quote"] == {"id": str(doomed.id), "deleted": True, "sender_id": None,
                                              "sender": None, "kind": None, "excerpt": ""}
    # A thread is still the direct answers of a first message; an answer opens none.
    assert rows[str(root1.id)]["reply_count"] == 1
    assert ids(client.get(f"/messaging/messages/{root1.id}/thread/").data) == [str(answer1.id)]
    assert client.get(f"/messaging/messages/{answer1.id}/thread/").status_code == 404


@pytest.mark.django_db
def test_any_message_of_the_same_chat_can_be_answered_an_answer_too(domain):
    conversation, users = domain
    alice, bob = client_for(users["alice"]), client_for(users["bob"])
    root = alice.post(url(conversation), {"body": "root"}, format="json").data
    first = bob.post(url(conversation), {"body": "first", "reply_to": root["id"]}, format="json")
    second = alice.post(url(conversation), {"body": "second", "reply_to": first.data["id"]}, format="json")

    assert first.status_code == 201 and second.status_code == 201
    assert first.data["reply_to_id"] == root["id"] and first.data["quote"]["id"] == root["id"]
    assert second.data["reply_to_id"] == first.data["id"]
    assert second.data["quote"]["id"] == first.data["id"] and second.data["quote"]["excerpt"] == "first"
    assert second.data["quote"]["sender"] == {"id": users["bob"].pk, "display_name": "Bob Bee"}
    assert alice.get(f"/messaging/messages/{root['id']}/").data["reply_count"] == 1

    other = Conversation.objects.create(app=conversation.app, scope=conversation.scope, kind="group")
    ConversationParticipant.objects.create(conversation=other, user=users["alice"])
    elsewhere = Message.objects.create(conversation=other, sender=users["alice"], body="elsewhere")
    assert alice.post(url(conversation), {"body": "x", "reply_to": str(elsewhere.id)}, format="json").status_code == 400
    assert alice.post(url(conversation), {"body": "x", "reply_to": str(uuid.uuid4())}, format="json").status_code == 404
    assert Message.objects.filter(conversation=conversation).count() == 3


def _own_state_domain(conversation, users):
    alice, bob = client_for(users["alice"]), client_for(users["bob"])
    head = alice.post(url(conversation), {"body": "head"}, format="json").data
    poll = alice.post(f"/messaging/conversations/{conversation.id}/polls/", {"question": "Lunch?", "options": ["a", "b"]}, format="json").data
    options = {option["text"]: option["id"] for option in poll["options"]}
    tail = alice.post(url(conversation), {"body": "tail"}, format="json").data
    assert alice.post(f"/messaging/polls/{poll['id']}/vote/", {"option_ids": [options["a"]]}, format="json").status_code == 200
    assert bob.post(f"/messaging/polls/{poll['id']}/vote/", {"option_ids": [options["b"]]}, format="json").status_code == 200
    # Distinct times: posted back to back, a coarse clock would tie them and the cursors below would be undefined.
    start = timezone.now() - timedelta(hours=1)
    for index, message_id in enumerate((head["id"], poll["message_id"], tail["id"])):
        Message.objects.filter(pk=message_id).update(created_at=start + timedelta(seconds=index))
    for client, emojis in ((alice, (THUMB, PARTY)), (bob, (THUMB,))):
        for emoji in emojis:
            assert client.post(f"/messaging/messages/{poll['message_id']}/reactions/", {"emoji": emoji}, format="json").status_code == 200
    return poll["message_id"], options, head, tail


@pytest.mark.django_db
def test_every_rest_message_says_which_votes_and_reactions_are_the_viewers_own(domain):
    conversation, users = domain
    message_id, options, head, tail = _own_state_domain(conversation, users)
    viewer = client_for(users["alice"])
    after_cursor = page(viewer, conversation, limit=1)["next_cursor"]
    before_cursor = page(viewer, conversation, latest=True)["newer_cursor"]

    def find(data): return next(row for row in data["results"] if row["id"] == message_id)
    getters = {
        "listing": lambda c: find(c.get(url(conversation)).data),
        "latest": lambda c: find(page(c, conversation, latest=True)),
        "before": lambda c: find(page(c, conversation, before=before_cursor)),
        "after": lambda c: find(page(c, conversation, after=after_cursor)),
        "around": lambda c: find(page(c, conversation, around=message_id)),
        "single": lambda c: c.get(f"/messaging/messages/{message_id}/").data,
    }
    expected = {"alice": ([options["a"]], {THUMB: True, PARTY: True}), "bob": ([options["b"]], {THUMB: True, PARTY: False}),
                "carol": ([], {THUMB: False, PARTY: False})}
    cores = []
    for name, (voted, reacted) in expected.items():
        for label, getter in getters.items():
            row = getter(client_for(users[name]))
            assert row["poll"]["voted_option_ids"] == voted, (name, label)
            assert {r["emoji"]: r["reacted"] for r in row["reactions"]} == reacted, (name, label)
            assert {r["emoji"]: r["count"] for r in row["reactions"]} == {THUMB: 2, PARTY: 1}, (name, label)
            cores.append({key: value for key, value in row["poll"].items() if key != "voted_option_ids"})
    assert all(core == cores[0] for core in cores)

    # An answer in a thread, a reaction answered with the message, and the author's own edit.
    answer = client_for(users["bob"]).post(url(conversation), {"body": "re", "reply_to": head["id"]}, format="json").data
    assert client_for(users["alice"]).post(f"/messaging/messages/{answer['id']}/reactions/", {"emoji": THUMB}, format="json").status_code == 200
    for name, flag in (("alice", True), ("bob", False)):
        thread = client_for(users[name]).get(f"/messaging/messages/{head['id']}/thread/").data["results"]
        assert [{r["emoji"]: r["reacted"] for r in row["reactions"]} for row in thread] == [{THUMB: flag}]
    reacted = client_for(users["carol"]).post(f"/messaging/messages/{message_id}/reactions/", {"emoji": THUMB}, format="json")
    assert {r["emoji"]: (r["count"], r["reacted"]) for r in reacted.data["reactions"]} == {THUMB: (3, True), PARTY: (1, False)}
    edited = viewer.patch(f"/messaging/messages/{message_id}/", {"body": "edited"}, format="json").data
    assert edited["poll"]["voted_option_ids"] == [options["a"]]
    assert {r["emoji"]: r["reacted"] for r in edited["reactions"]} == {THUMB: True, PARTY: True}


@pytest.mark.django_db
def test_live_frames_and_serialize_message_never_carry_what_is_the_viewers_own(domain, monkeypatch, django_capture_on_commit_callbacks):
    conversation, users = domain
    sent = []
    monkeypatch.setattr("django_core_micha.messaging.realtime.push_to_users", lambda recipients, frame: sent.append(frame))
    alice, bob = client_for(users["alice"]), client_for(users["bob"])
    with django_capture_on_commit_callbacks(execute=True):
        head = alice.post(url(conversation), {"body": "head"}, format="json").data
        poll = alice.post(f"/messaging/conversations/{conversation.id}/polls/", {"question": "q", "options": ["a", "b"]}, format="json").data
    with django_capture_on_commit_callbacks(execute=True):
        assert bob.post(f"/messaging/polls/{poll['id']}/vote/", {"option_ids": [poll["options"][0]["id"]]}, format="json").status_code == 200
        assert bob.post(f"/messaging/messages/{poll['message_id']}/reactions/", {"emoji": THUMB}, format="json").status_code == 200
    with django_capture_on_commit_callbacks(execute=True):
        answer = bob.post(url(conversation), {"body": "re", "reply_to": head["id"]}, format="json")

    assert {frame["type"] for frame in sent} >= {"message", "poll_updated", "reaction"}
    for frame in sent:
        text = json.dumps(frame, default=str)
        assert "voted_option_ids" not in text and "reacted" not in text, frame["type"]
    frame = next(f for f in sent if f["type"] == "message" and f["message"]["id"] == answer.data["id"])["message"]
    assert frame["quote"] == {"id": head["id"], "deleted": False, "sender_id": users["alice"].pk,
                              "sender": {"id": users["alice"].pk, "display_name": "Alice Ant"}, "kind": "chat", "excerpt": "head"}
    projection = serialize_message(Message.objects.select_related("conversation__app", "sender", "poll").get(pk=poll["message_id"]))
    assert "voted_option_ids" not in projection["poll"]
    assert all(set(item) == {"emoji", "count"} for item in projection["reactions"])
    rest = [client_for(users[name]).get(f"/messaging/messages/{poll['message_id']}/").data["poll"] for name in ("alice", "bob")]
    assert rest[0]["voted_option_ids"] == [] and rest[1]["voted_option_ids"] == [poll["options"][0]["id"]]
    for viewer_poll in rest:
        assert {k: v for k, v in viewer_poll.items() if k != "voted_option_ids"} == projection["poll"]


@pytest.mark.django_db
def test_the_quote_of_an_answer_to_a_deleted_poll_carries_no_question_and_no_sender(domain):
    conversation, users = domain
    alice, bob = users["alice"], users["bob"]
    start = timezone.now() - timedelta(hours=1)
    poll_message = make(conversation, alice, start, kind="poll")
    poll = Poll.objects.create(message=poll_message, question="Secret lunch question?", created_by=alice)
    PollOption.objects.bulk_create([PollOption(poll=poll, text=text, order=i) for i, text in enumerate("ab")])
    answer = make(conversation, bob, start + timedelta(minutes=1), body="to the poll", reply_to=poll_message)
    assert client_for(alice).delete(f"/messaging/messages/{poll_message.id}/").status_code == 204

    data = page(client_for(bob), conversation, latest=True, include_replies=True)
    row = next(item for item in data["results"] if item["id"] == str(answer.id))
    assert row["quote"] == {"id": str(poll_message.id), "deleted": True, "sender_id": None, "sender": None, "kind": None, "excerpt": ""}
    assert "Secret lunch" not in json.dumps(row, default=str)
    single = client_for(bob).get(f"/messaging/messages/{answer.id}/").data
    assert single["quote"] == row["quote"]


@pytest.mark.django_db
def test_paging_with_answers_returns_every_message_exactly_once(domain):
    conversation, users = domain
    _rich(conversation, users, 4)
    expected = ordered_ids(conversation, replies=True)
    client = client_for(users["bob"])

    for limit in (4, 5, 9):
        assert read_back(client, conversation, limit, include_replies=True) == expected
        assert read_forward(client, conversation, limit, include_replies=True) == expected
    for target in (0, 3, 14, len(expected) - 1):
        middle = page(client, conversation, around=expected[target], limit=7, include_replies=True)
        older = ids(page(client, conversation, before=middle["older_cursor"], limit=100, include_replies=True)) if middle["has_older"] else []
        newer = ids(page(client, conversation, after=middle["newer_cursor"], limit=100, include_replies=True)) if middle["has_newer"] else []
        assert older + ids(middle) + newer == expected, target


@pytest.mark.django_db
def test_without_answers_the_pages_skip_them_and_the_flags_speak_of_first_messages_only(domain):
    conversation, users = domain
    alice, bob = users["alice"], users["bob"]
    start = timezone.now() - timedelta(hours=1)
    root0 = make(conversation, alice, start, body="root0")
    answer0 = make(conversation, bob, start + timedelta(seconds=1), body="a0", reply_to=root0)
    root1 = make(conversation, alice, start + timedelta(seconds=2), body="root1")
    answer1 = make(conversation, bob, start + timedelta(seconds=3), body="a1", reply_to=root1)
    client = client_for(bob)

    plain = page(client, conversation, after=cursor_for(root0), limit=1)
    assert ids(plain) == [str(root1.id)] and plain["has_newer"] is False and plain["has_older"] is True
    with_answers = page(client, conversation, after=cursor_for(root0), limit=1, include_replies=True)
    assert ids(with_answers) == [str(answer0.id)] and with_answers["has_newer"] is True
    plain = page(client, conversation, before=cursor_for(root1), limit=1)
    assert ids(plain) == [str(root0.id)] and plain["has_older"] is False and plain["has_newer"] is True
    with_answers = page(client, conversation, before=cursor_for(root1), limit=1, include_replies=True)
    assert ids(with_answers) == [str(answer0.id)] and with_answers["has_older"] is True
    assert ids(page(client, conversation, latest=True, limit=10)) == [str(root0.id), str(root1.id)]
    # Nothing but an answer after the cursor: no first message follows.
    empty = page(client, conversation, after=cursor_for(root1), limit=10)
    assert empty["results"] == [] and empty["has_newer"] is False and str(answer1.id) not in ids(empty)


@pytest.mark.django_db
def test_an_empty_page_says_what_the_next_call_with_its_cursor_returns(domain):
    conversation, users = domain
    client = client_for(users["bob"])
    first, second, third = seed(conversation, users["alice"], 3)

    # Empty `before` page at the very first message: something lies after it, nothing before.
    empty = page(client, conversation, before=cursor_for(first))
    assert empty["results"] == [] and empty["has_older"] is False and empty["older_cursor"] is None
    assert empty["has_newer"] is True and position(empty["newer_cursor"]) == position(cursor_for(first))
    assert ids(page(client, conversation, after=empty["newer_cursor"])) == [str(second.id), str(third.id)]
    # Empty `after` page at the newest message: something lies before it, nothing after.
    empty = page(client, conversation, after=cursor_for(third))
    assert empty["results"] == [] and empty["has_newer"] is False
    assert empty["has_older"] is True and position(empty["older_cursor"]) == position(cursor_for(third))
    assert ids(page(client, conversation, before=empty["older_cursor"])) == [str(first.id), str(second.id)]

    # With one message only, the cursor itself is not "older" or "newer" than itself.
    Message.objects.filter(pk__in=[second.pk, third.pk]).delete()
    alone = page(client, conversation, after=cursor_for(first))
    assert alone["results"] == [] and alone["has_older"] is False and alone["older_cursor"] is None
    assert page(client, conversation, after=alone["newer_cursor"])["results"] == []
    alone = page(client, conversation, before=cursor_for(first))
    assert alone["results"] == [] and alone["has_newer"] is False and alone["newer_cursor"] is None and alone["has_older"] is False


def _rich(conversation, users, rounds):
    alice, bob = users["alice"], users["bob"]
    newest = Message.objects.filter(conversation=conversation).order_by("-created_at").first()
    clock = newest.created_at if newest else timezone.now() - timedelta(days=1)

    def new(**fields):
        # A distinct time per row: on a coarse clock rows would tie and sort by their random id,
        # which moves polls from one side of the `around` target to the other.
        nonlocal clock
        clock += timedelta(milliseconds=1)
        row = Message.objects.create(conversation=conversation, **fields)
        Message.objects.filter(pk=row.pk).update(created_at=clock)
        return row

    for number in range(rounds):
        root = new(sender=alice, body=f"root{number}")
        answer = new(sender=bob, body="a", reply_to=root)
        new(sender=alice, body="aa", reply_to=answer)
        poll_message = new(sender=bob, kind="poll")
        poll = Poll.objects.create(message=poll_message, question="q", created_by=bob)
        options = [PollOption.objects.create(poll=poll, text=text, order=i) for i, text in enumerate("xy")]
        PollVote.objects.create(option=options[0], user=alice); PollVote.objects.create(option=options[1], user=bob)
        new(sender=alice, body="to poll", reply_to=poll_message)
        for user in (alice, bob):
            MessageReaction.objects.create(message=root, user=user, emoji=THUMB)
        MessageAttachment.objects.create(message=root, blob_key="k", filename="f.png", content_type="image/png", byte_size=1, sha256="0" * 64)
        gone = new(sender=bob, body="gone")
        new(sender=alice, body="to gone", reply_to=gone)
        Message.objects.filter(pk=gone.pk).update(deleted_at=timezone.now(), body=None)


def _measure(client, conversation):
    ordered = ordered_ids(conversation, replies=True)
    latest = page(client, conversation, latest=True, limit=100, include_replies=True)
    first_cursor = page(client, conversation, limit=1, include_replies=True)["next_cursor"]
    modes = {"latest": {"latest": True}, "before": {"before": latest["newer_cursor"]}, "after": {"after": first_cursor},
             "around": {"around": ordered[7]}, "legacy": {}}  # polls on both sides of it, so every kind of fetch happens
    result = {}
    for name, params in modes.items():
        with CaptureQueriesContext(connection) as captured:
            response = get(client, conversation, limit=100, include_replies=True, **params)
        assert response.status_code == 200
        result[name] = (len(captured.captured_queries), len(response.data["results"]))
    return result


@pytest.mark.django_db
def test_a_page_needs_the_same_number_of_database_calls_for_few_and_many_messages(domain):
    conversation, users = domain
    client = client_for(users["alice"])
    _rich(conversation, users, 2)
    _measure(client, conversation)  # warm-up: one-time caches must not count
    small = _measure(client, conversation)
    _rich(conversation, users, 12)
    large = _measure(client, conversation)

    for mode in small:
        assert large[mode][1] > small[mode][1] >= 4, mode
        assert large[mode][0] == small[mode][0], (mode, small[mode], large[mode])
