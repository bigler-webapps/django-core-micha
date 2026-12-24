import inspect
import json
from datetime import timedelta
from io import BytesIO
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from django_core_micha.messaging import urls as messaging_urls
from django_core_micha.messaging.access import MessagingPermissionDenied
from django_core_micha.messaging.attachments import create_attachment
from django_core_micha.messaging.crypto import register_messaging_app
from django_core_micha.messaging.models import (Conversation, ConversationParticipant, Message, MessageThreadReceipt,
                                                 MessagingApp, MessagingScope, Poll, PollOption)
from django_core_micha.messaging.notifications import register_messaging_notification_type
from django_core_micha.messaging.policy import MembershipSnapshot, register_messaging_policy, unregister_messaging_policy
from django_core_micha.notifications.models import NotificationRecipient

THUMB = "\U0001F44D"
USERNAMES = ("author", "member", "guest", "reader", "stranger", "left", "left_guest", "foreign", "nameless")
ROLES = ("member", "guest", "reader", "stranger", "left", "left_guest", "foreign")
COLUMN = {"member": "member", "guest": "guest", "left_guest": "guest", "reader": "reader", "stranger": "deny", "left": "deny", "foreign": "foreign"}
ALL = frozenset({"open_group", "open_broadcast", "create_managed", "read_receipt_detail", "manage_config"})
NO_CONFIG = ALL - {"manage_config"}


class AppPolicy:
    """author/member belong; guest, left_guest and foreign are allowed without belonging; reader may
    only view; stranger and left get nothing. `can_post` says yes to everybody, so every refusal
    below has to come from the core."""
    def __init__(self):
        self.asked, self.recipients, self.narrow, self.denied_kinds = [], [], None, set()
        self.rights = {"author": ALL, "member": ALL, "guest": NO_CONFIG, "left_guest": NO_CONFIG, "foreign": NO_CONFIG,
                       "reader": frozenset({"read_receipt_detail"})}
    def can_open_direct(self, **kwargs): return True
    def can_view_conversation(self, **kwargs): return kwargs["actor"].username in {"author", "member", "reader"}
    def can_post(self, **kwargs): return kwargs["message_kind"] not in self.denied_kinds
    def moderation_rights(self, **kwargs): return self.rights.get(kwargs["actor"].username, frozenset())
    def resolve_recipients(self, **kwargs): return self.recipients
    def provision_membership(self, **kwargs): return MembershipSnapshot([])
    def validate_scope(self, **kwargs):
        if kwargs["actor"].username in {"stranger", "left", "reader"}: raise MessagingPermissionDenied("no")
        return {}
    def has_access_without_membership(self, **kwargs):
        self.asked.append((kwargs["conversation"].pk, kwargs["conversation"].kind))
        return kwargs["actor"].username in {"guest", "left_guest", "foreign"}
    def visible_participants(self, **kwargs): return kwargs["participants"] if self.narrow is None else self.narrow(**kwargs)


class DenyPolicy(AppPolicy):
    def can_open_direct(self, **kwargs): return False
    def can_view_conversation(self, **kwargs): return False
    def can_post(self, **kwargs): return False
    def moderation_rights(self, **kwargs): return frozenset()
    def validate_scope(self, **kwargs): raise MessagingPermissionDenied("no")
    def has_access_without_membership(self, **kwargs):
        super().has_access_without_membership(**kwargs); return False


class OpenPolicy(AppPolicy):
    """An app that allows everything, to everybody."""
    def can_view_conversation(self, **kwargs): return True
    def moderation_rights(self, **kwargs): return ALL | {"edit_any", "delete_any"}
    def validate_scope(self, **kwargs): return {}
    def has_access_without_membership(self, **kwargs):
        super().has_access_without_membership(**kwargs); return True


class PlainPolicy:
    """Only the methods every app has: no optional one."""
    def can_open_direct(self, **kwargs): return True
    def can_view_conversation(self, **kwargs): return kwargs["actor"].username in {"author", "member", "reader"}
    def can_post(self, **kwargs): return True
    def moderation_rights(self, **kwargs): return ALL
    def resolve_recipients(self, **kwargs): return []
    def provision_membership(self, **kwargs): return MembershipSnapshot([])
    def validate_scope(self, **kwargs): return {}


def _png():
    from PIL import Image
    buffer = BytesIO(); Image.new("RGB", (8, 6), "red").save(buffer, format="PNG")
    return buffer.getvalue()


def upload():
    return SimpleUploadedFile("up.png", _png(), content_type="image/png")


def fill(conversation, author):
    msg = Message.objects.create(conversation=conversation, sender=author, body="first")
    reply = Message.objects.create(conversation=conversation, sender=author, body="answer", reply_to=msg)
    poll_message = Message.objects.create(conversation=conversation, sender=author, kind="poll")
    poll = Poll.objects.create(message=poll_message, question="q", created_by=author)
    option = PollOption.objects.create(poll=poll, text="yes", order=0)
    PollOption.objects.create(poll=poll, text="no", order=1)
    attachment = create_attachment(message=msg, upload=upload(), order=0)
    # Distinct times: on a coarse clock rows tie and sort by their random id, so `msg` would not stay the first one.
    for seconds, row in enumerate((msg, reply, poll_message)):
        Message.objects.filter(pk=row.pk).update(created_at=timezone.now() - timedelta(seconds=3 - seconds))
    return {"msg": msg, "reply": reply, "poll": poll, "option": option, "attachment": attachment}


def build_world(app_key, users):
    app = MessagingApp.objects.create(app_key=app_key, keyset_id="test")
    scope = MessagingScope.objects.create(app=app, kind="global")
    object_scope = MessagingScope.objects.create(app=app, kind="object", content_type=ContentType.objects.get_for_model(get_user_model()), object_id="1")
    world = SimpleNamespace(app=app, scope=scope, object_scope=object_scope, author=users["author"])
    for kind in ("group", "broadcast", "managed"):
        conversation = Conversation.objects.create(app=app, scope=scope, kind=kind, external_key=f"k-{kind}")
        for name in ("author", "member"):
            ConversationParticipant.objects.create(conversation=conversation, user=users[name])
        for name in ("left", "left_guest"):
            ConversationParticipant.objects.create(conversation=conversation, user=users[name], removed_at=timezone.now())
        setattr(world, kind, conversation)
    world.conv = world.group
    vars(world).update(fill(world.group, users["author"]))
    return world


@pytest.fixture
def d(db, settings, tmp_path):
    settings.ROOT_URLCONF = "django_core_micha.api_urls"
    keys = ("access-app", "access-other-app", "access-open-app")
    with override_settings(MESSAGING_KEYRINGS={key: [Fernet.generate_key().decode()] for key in keys}, MEDIA_ROOT=tmp_path):
        for key in keys: register_messaging_app(key)
        users = {name: get_user_model().objects.create_user(
            username=name, email=f"{name}@example.test", **({} if name == "nameless" else {"first_name": name.title(), "last_name": "X"})) for name in USERNAMES}
        policy, denying, opening = AppPolicy(), DenyPolicy(), OpenPolicy()
        for key, one in zip(keys, (policy, denying, opening)): register_messaging_policy(key, one)
        home, other, open_world = (build_world(key, users) for key in keys)
        policy.recipients = opening.recipients = list(users.values())
        direct = Conversation.objects.create(app=open_world.app, scope=open_world.scope, kind="direct", user_low=users["author"], user_high=users["member"])
        for name in ("author", "member"): ConversationParticipant.objects.create(conversation=direct, user=users[name])
        open_direct = SimpleNamespace(**{**vars(open_world), **fill(direct, users["author"]), "conv": direct})
        yield SimpleNamespace(users=users, home=home, other=other, open=open_world, open_direct=open_direct,
                              policy=policy, denying=denying, opening=opening)
    for key in keys: unregister_messaging_policy(key)


def client_for(user):
    client = APIClient(); client.force_authenticate(user)
    return client


def R(name, method, kw, payload, member, guest, reader, deny, foreign=None, fmt="json"):
    expect = {"member": member, "guest": guest, "reader": reader, "deny": deny}
    if foreign is not None: expect["foreign"] = foreign
    return name, method, kw, payload, fmt, expect


CONV = lambda w: {"conversation_id": w.conv.id}
MSG = lambda w: {"message_id": w.msg.id}
SCOPE = lambda w: {"scope": str(w.scope.pk)}
# A reader that may not write: sending a message, file or poll is refused (403); the routes that
# need write access to an existing object (reaction, vote, close, read, thread read) answer 404.
SEND_REFUSED, WRITE_HIDDEN = 403, 404

ROUTES = [
    R("messaging-read-status-batch", "post", lambda w: {}, lambda w: {"message_ids": [str(w.msg.id)]}, 200, 200, 200, 200),
    R("messaging-conversations", "get", lambda w: {}, None, 200, 200, 200, 200),
    R("messaging-direct", "post", lambda w: {}, lambda w: {"target_user_id": str(w.author.pk), "scope": str(w.scope.pk)}, 201, 201, 201, 201, foreign=403),
    R("messaging-group", "post", lambda w: {}, lambda w: {**SCOPE(w), "external_key": "k-group"}, 201, 201, 403, 403),
    R("messaging-broadcast", "post", lambda w: {}, lambda w: {**SCOPE(w), "external_key": "k-broadcast"}, 201, 201, 403, 403),
    R("messaging-managed", "post", lambda w: {}, lambda w: {**SCOPE(w), "external_key": "k-managed"}, 201, 201, 403, 403),
    R("messaging-object-thread", "post", lambda w: {}, lambda w: {"scope": str(w.object_scope.pk)}, 201, 201, 403, 403),
    R("messaging-conversation", "get", CONV, None, 200, 200, 200, 404),
    R("messaging-announcement-mail", "get", CONV, None, 200, 200, 403, 404),
    R("messaging-participants", "get", CONV, None, 200, 200, 200, 404),
    R("messaging-messages", "get", CONV, None, 200, 200, 200, 404),
    R("messaging-messages", "post", CONV, lambda w: {"body": "hi"}, 201, 201, SEND_REFUSED, 404),
    R("messaging-attachments", "post", CONV, lambda w: {"files[]": upload()}, 201, 201, SEND_REFUSED, 404, fmt="multipart"),
    R("messaging-polls", "post", CONV, lambda w: {"question": "q2", "options": ["a", "b"]}, 201, 201, SEND_REFUSED, 404),
    R("messaging-config", "get", CONV, None, 200, 200, 200, 404),
    R("messaging-config", "patch", CONV, lambda w: {"config": {"x": 1}}, 200, 403, 403, 404),
    R("messaging-read", "post", CONV, None, 204, 204, WRITE_HIDDEN, 404),
    R("messaging-message", "get", MSG, None, 200, 200, 200, 404),
    R("messaging-message", "patch", MSG, lambda w: {"body": "edited"}, 403, 403, 403, 404),
    R("messaging-message", "delete", MSG, None, 403, 403, 403, 404),
    R("messaging-reactions", "post", MSG, lambda w: {"emoji": THUMB}, 200, 200, WRITE_HIDDEN, 404),
    R("messaging-reaction", "delete", lambda w: {"message_id": w.msg.id, "emoji": THUMB}, None, 204, 204, WRITE_HIDDEN, 404),
    R("messaging-read-status", "get", MSG, None, 200, 200, 200, 404),
    R("messaging-thread", "get", lambda w: {"root_id": w.msg.id}, None, 200, 200, 200, 404),
    R("messaging-thread-read", "post", lambda w: {"root_id": w.msg.id}, None, 200, 200, WRITE_HIDDEN, 404),
    R("messaging-poll-vote", "post", lambda w: {"poll_id": w.poll.id}, lambda w: {"option_ids": [str(w.option.id)]}, 200, 200, WRITE_HIDDEN, 404),
    R("messaging-poll-close", "post", lambda w: {"poll_id": w.poll.id}, None, 403, 403, WRITE_HIDDEN, 404),
    R("messaging-attachment", "get", lambda w: {"attachment_id": w.attachment.id}, None, 200, 200, 200, 404),
    R("messaging-attachment-thumbnail", "get", lambda w: {"attachment_id": w.attachment.id}, None, 200, 200, 200, 404),
    R("messaging-unread-count", "get", lambda w: {}, None, 200, 200, 200, 200),
    R("messaging-archive", "post", CONV, None, 204, 404, 404, 404),
    R("messaging-preferences", "post", CONV, lambda w: {"muted": True}, 200, 404, 404, 404),
]


def call(client, row, w):
    name, method, kwargs, payload, fmt, _ = row
    data = payload(w) if payload else (None if method == "get" else {})
    return getattr(client, method)(reverse(name, kwargs=kwargs(w)), data, **({} if method == "get" else {"format": fmt}))


def state(d):
    ids = [c.pk for w in (d.home, d.other) for c in (w.group, w.broadcast, w.managed)]
    rows = ConversationParticipant.objects.filter(conversation_id__in=ids).order_by("conversation_id", "user_id")
    return (list(rows.values_list("conversation_id", "user_id", "removed_at", "last_read_at", "archived_at", "muted", "email_enabled", "push_enabled", "last_delivered_at")),
            list(MessageThreadReceipt.objects.order_by("root_id", "user_id").values_list("root_id", "user_id", "last_read_at")))


def test_the_table_has_a_row_for_every_route_and_method_of_the_messaging_urls():
    wanted = set()
    for pattern in messaging_urls.urlpatterns:
        view_class = getattr(pattern.callback, "cls", None) or pattern.callback.view_class
        routed = pattern.callback.view_initkwargs.get("http_method_names", view_class.http_method_names)
        for method in ("get", "post", "put", "patch", "delete"):
            handler = getattr(view_class, method, None)
            if handler and method in routed:
                takes = set(inspect.signature(handler).parameters) - {"self", "request", "args", "kwargs"}
                assert takes == set(pattern.pattern.converters), f"{method.upper()} {pattern.name} takes the wrong arguments"
                wanted.add((pattern.name, method))
    listed = [(row[0], row[1]) for row in ROUTES]
    assert len(listed) == len(set(listed))
    assert set(listed) == wanted


@pytest.mark.django_db
@pytest.mark.parametrize("role", ROLES)
def test_every_call_of_the_messaging_part_for_each_kind_of_caller(d, role):
    w = d.other if role == "foreign" else d.home
    client = client_for(d.users[role])
    for row in ROUTES:
        before = state(d)
        response = call(client, row, w)
        want = row[5].get(COLUMN[role], row[5]["deny"])
        allowed = want if isinstance(want, tuple) else (want,)
        assert response.status_code in allowed, f"{role} {row[1].upper()} {row[0]}: {response.status_code} {getattr(response, 'data', '')}"
        if role != "member":
            assert state(d) == before, f"{role} {row[1].upper()} {row[0]} created or changed a participant row, receipt or read state"
    foreign_ids = {c.pk for c in (d.other.group, d.other.broadcast, d.other.managed)}
    assert bool({pk for pk, _ in d.denying.asked}) == (role == "foreign")
    assert not {pk for pk, _ in d.policy.asked} & foreign_ids


@pytest.mark.django_db
def test_a_guest_reads_and_writes_without_belonging(d, monkeypatch, django_capture_on_commit_callbacks):
    w, guest = d.home, d.users["guest"]
    register_messaging_notification_type("access-app")
    sent = []
    monkeypatch.setattr("django_core_micha.messaging.realtime.push_to_users", lambda users, frame: sent.append(([u.pk for u in users], frame["type"])))
    client, author, member = client_for(guest), client_for(d.users["author"]), client_for(d.users["member"])
    messages, polls = (reverse(name, kwargs=CONV(w)) for name in ("messaging-messages", "messaging-polls"))
    with django_capture_on_commit_callbacks(execute=True):
        posted = client.post(messages, {"body": "from a guest"}, format="json")
        announced = client.post(messages, {"kind": "announcement", "title": "News", "body": "Read this"}, format="json")
        poll = client.post(polls, {"question": "Which?", "options": ["a", "b"]}, format="json")
        voted = client.post(reverse("messaging-poll-vote", kwargs={"poll_id": poll.data["id"]}), {"option_ids": [poll.data["options"][0]["id"]]}, format="json")
        reacted = client.post(reverse("messaging-reactions", kwargs=MSG(w)), {"emoji": THUMB}, format="json")
        attached = client.post(reverse("messaging-attachments", kwargs=CONV(w)), {"files[]": upload()}, format="multipart")
        read = client.post(reverse("messaging-read", kwargs=CONV(w)), {}, format="json")
        thread_read = client.post(reverse("messaging-thread-read", kwargs={"root_id": w.msg.id}), {}, format="json")
        author.post(messages, {"body": "later"}, format="json")

    assert (posted.status_code, announced.status_code, poll.status_code, attached.status_code) == (201, 201, 201, 201)
    assert posted.data["sender_id"] == guest.pk and announced.data["kind"] == "announcement" and len(attached.data["attachments"]) == 1
    assert voted.status_code == 200 and voted.data["voted_option_ids"] == [poll.data["options"][0]["id"]]
    assert reacted.data["reactions"] == [{"emoji": THUMB, "count": 1, "reacted": True}]
    assert read.status_code == 204 and thread_read.status_code == 200 and thread_read.data == {"last_read_at": None}
    # Own messages can be edited, deleted and a poll closed by the guest (the existing rules).
    assert client.patch(reverse("messaging-message", kwargs={"message_id": posted.data["id"]}), {"body": "edited"}, format="json").data["body"] == "edited"
    assert client.delete(reverse("messaging-message", kwargs={"message_id": posted.data["id"]})).status_code == 204
    assert client.post(reverse("messaging-poll-close", kwargs={"poll_id": poll.data["id"]}), {}, format="json").data["closed_at"] is not None
    # Nothing belongs to the guest: no row, no read state, nothing unread, no receipt count, no notice.
    assert not ConversationParticipant.objects.filter(user=guest).exists() and not MessageThreadReceipt.objects.filter(user=guest).exists()
    assert client.get(reverse("messaging-unread-count")).data == {"unread_count": 0, "by_conversation": {}}
    assert str(w.conv.id) not in [row["id"] for row in client.get(reverse("messaging-conversations")).data["results"]]
    assert not NotificationRecipient.objects.filter(user=guest).exists() and NotificationRecipient.objects.filter(user=d.users["member"]).exists()
    assert all(guest.pk not in users for users, _ in sent) and any(d.users["member"].pk in users for users, _ in sent)
    assert not {"read_state", "thread_read_state"} & {kind for _, kind in sent}
    status = author.get(reverse("messaging-read-status", kwargs=MSG(w))).data
    assert (status["recipient_count"], status["read_count"], status["all_read"]) == (1, 0, False)
    assert [row["user_id"] for row in status["recipient_detail"]] == [d.users["member"].pk]
    member.post(reverse("messaging-read", kwargs=CONV(w)), {}, format="json")
    assert author.get(reverse("messaging-read-status", kwargs=MSG(w))).data["all_read"] is True


@pytest.mark.django_db
def test_reopening_a_keyed_chat_adds_no_row_for_somebody_with_access_without_membership(d):
    w = d.home
    for name in ("guest", "left_guest"):
        client = client_for(d.users[name])
        for route, kind in (("messaging-group", "group"), ("messaging-broadcast", "broadcast"), ("messaging-managed", "managed")):
            response = client.post(reverse(route), {"scope": str(w.scope.pk), "external_key": f"k-{kind}"}, format="json")
            assert response.status_code == 201 and response.data["id"] == str(getattr(w, kind).id)
            assert response.data["is_member"] is False and response.data["member_count"] == 2
    assert not ConversationParticipant.objects.filter(user=d.users["guest"]).exists()
    assert not ConversationParticipant.objects.filter(user=d.users["left_guest"], removed_at__isnull=True).exists()
    # The app's own participants are still added, as before.
    client_for(d.users["guest"]).post(reverse("messaging-group"), {**SCOPE(w), "external_key": "k-group", "participant_ids": [d.users["stranger"].pk]}, format="json")
    assert ConversationParticipant.objects.filter(conversation=w.group, user=d.users["stranger"], removed_at__isnull=True).exists()
    assert not ConversationParticipant.objects.filter(user=d.users["guest"]).exists()


@pytest.mark.django_db
def test_opening_a_new_keyed_chat_does_not_make_somebody_with_access_without_belonging_a_member(d):
    client = client_for(d.users["guest"])
    keyed = client.post(reverse("messaging-group"), {**SCOPE(d.home), "external_key": "fresh"}, format="json")

    assert keyed.status_code == 201 and keyed.data["is_member"] is False
    created = Conversation.objects.get(pk=keyed.data["id"])
    assert created.external_key == "fresh" and not ConversationParticipant.objects.filter(conversation=created).exists()
    # Without a key the creator of an ad-hoc chat joins, as before; the app's own participants join in both cases.
    adhoc = client.post(reverse("messaging-group"), {**SCOPE(d.home), "participant_ids": [d.users["member"].pk]}, format="json")
    assert adhoc.status_code == 201 and adhoc.data["is_member"] is True
    assert set(ConversationParticipant.objects.filter(conversation=adhoc.data["id"]).values_list("user__username", flat=True)) == {"guest", "member"}
    with_people = client.post(reverse("messaging-group"), {**SCOPE(d.home), "external_key": "fresh-2", "participant_ids": [d.users["member"].pk]}, format="json")
    assert set(ConversationParticipant.objects.filter(conversation=with_people.data["id"]).values_list("user__username", flat=True)) == {"member"}


@pytest.mark.django_db
def test_opening_a_chat_one_may_not_read_shows_nothing_of_it(d):
    w, nobody = d.home, d.users["nameless"]
    d.policy.rights["nameless"] = ALL  # may open a group chat, may not view this one
    Message.objects.create(conversation=w.group, sender=d.users["author"], kind="announcement", title="Secret title", body="Secret text")
    client = client_for(nobody)

    response = client.post(reverse("messaging-group"), {**SCOPE(w), "external_key": "k-group"}, format="json")
    assert response.status_code == 201 and response.data["id"] == str(w.group.id)
    for key in ("last_message", "latest_announcement", "first_unread_message_id", "member_count"):
        assert response.data[key] is None, key
    assert "Secret" not in json.dumps(response.data, default=str)
    assert client.get(reverse("messaging-conversation", kwargs={"conversation_id": w.group.id})).status_code == 404


@pytest.mark.django_db
def test_the_conversation_says_what_the_person_may_do(d):
    w, policy = d.home, d.policy
    url = reverse("messaging-conversation", kwargs=CONV(w))
    author, member = client_for(d.users["author"]), client_for(d.users["member"])
    flags = lambda data: tuple(data[key] for key in ("is_member", "member_count", "can_post", "can_announce", "can_create_poll", "can_see_read_receipts"))

    data = member.get(url).data
    assert flags(data) == (True, 2, True, True, True, True)
    assert data["last_read_at"] is None and data["first_unread_message_id"] == str(w.msg.id) and data["latest_announcement"] is None
    guest = client_for(d.users["guest"]).get(url).data
    assert flags(guest) == (False, 2, True, True, True, True)
    assert (guest["archived_at"], guest["muted"], guest["email_enabled"], guest["push_enabled"]) == (None, False, None, None)
    assert guest["last_read_at"] is None and guest["first_unread_message_id"] is None
    assert flags(client_for(d.users["reader"]).get(url).data) == (False, 2, False, False, False, True)

    old = author.post(reverse("messaging-messages", kwargs=CONV(w)), {"kind": "announcement", "title": "Old", "body": "Older text"}, format="json").data
    newest = author.post(reverse("messaging-messages", kwargs=CONV(w)), {"kind": "announcement", "title": "Newest", "body": "Dear all"}, format="json").data
    gone = author.post(reverse("messaging-messages", kwargs=CONV(w)), {"kind": "announcement", "title": "Gone", "body": "x"}, format="json").data
    author.delete(reverse("messaging-message", kwargs={"message_id": gone["id"]}))
    # Distinct times for every row, the local clock is coarse: the member's own message and a deleted one come
    # first, then the first message of somebody else, a second own message, the poll and the announcements.
    base = timezone.now() - timedelta(hours=1)
    own = Message.objects.create(conversation=w.conv, sender=d.users["member"], body="mine")
    own_later = Message.objects.create(conversation=w.conv, sender=d.users["member"], body="mine too")
    Message.objects.filter(pk=w.msg.pk).update(deleted_at=timezone.now(), body=None)
    for seconds, pk in ((0, own.pk), (1, w.msg.pk), (2, w.reply.pk), (2.5, own_later.pk), (3, w.poll.message_id),
                        (4, old["id"]), (5, newest["id"]), (6, gone["id"])):
        Message.objects.filter(pk=pk).update(created_at=base + timedelta(seconds=seconds))
    latest = member.get(url).data["latest_announcement"]
    assert set(latest) == {"id", "title", "excerpt", "sender_id", "sender", "created_at"}
    assert (latest["id"], latest["title"], latest["excerpt"]) == (newest["id"], "Newest", "Dear all")
    assert latest["sender"] == {"id": d.users["author"].pk, "display_name": "Author X"} and latest["created_at"] == base + timedelta(seconds=5)

    # Not the member's own message, not the deleted one: the first message of somebody else.
    assert member.get(url).data["first_unread_message_id"] == str(w.reply.id)
    # After a read up to the answer: the first message newer than `last_read_at` that is not the member's own.
    ConversationParticipant.objects.filter(conversation=w.conv, user=d.users["member"]).update(last_read_at=base + timedelta(seconds=2))
    assert member.get(url).data["first_unread_message_id"] == str(w.poll.message_id)
    ConversationParticipant.objects.filter(conversation=w.conv, user=d.users["member"]).update(last_read_at=base + timedelta(seconds=5))
    assert member.get(url).data["first_unread_message_id"] is None  # the only newer message is deleted

    member.post(reverse("messaging-read", kwargs=CONV(w)), {}, format="json")
    data = member.get(url).data
    assert data["last_read_at"] is not None and data["first_unread_message_id"] is None

    policy.denied_kinds = {"announcement"}
    assert flags(member.get(url).data)[2:5] == (True, False, True)
    policy.denied_kinds = {"poll"}
    assert flags(member.get(url).data)[2:5] == (True, True, False)
    policy.rights["member"] = frozenset()
    assert flags(member.get(url).data)[5] is False


@pytest.mark.django_db
def test_between_two_people_the_other_one_has_a_name_and_never_an_address(d):
    w, member = d.home, client_for(d.users["member"])
    made = member.post(reverse("messaging-direct"), {"target_user_id": str(d.users["author"].pk), "scope": str(w.scope.pk)}, format="json")
    nameless = member.post(reverse("messaging-direct"), {"target_user_id": str(d.users["nameless"].pk), "scope": str(w.scope.pk)}, format="json")
    assert made.data["other_user"] == {"id": d.users["author"].pk, "display_name": "Author X"} and made.data["other_user_id"] == d.users["author"].pk
    assert nameless.data["other_user"] == {"id": d.users["nameless"].pk, "display_name": None}
    assert (made.data["is_member"], made.data["member_count"], made.data["can_see_read_receipts"]) == (True, 2, False)
    rows = {row["id"]: row for row in member.get(reverse("messaging-conversations")).data["results"]}
    assert rows[made.data["id"]]["other_user"] == made.data["other_user"] and rows[str(w.group.id)]["other_user"] is None
    pages = [made.data, nameless.data, rows, member.get(reverse("messaging-participants", kwargs=CONV(w))).data,
             member.get(reverse("messaging-conversation", kwargs=CONV(w))).data,
             client_for(d.users["author"]).get(reverse("messaging-read-status", kwargs=MSG(w))).data]
    text = json.dumps(pages, default=str)
    assert "example.test" not in text and "nameless" not in text


@pytest.mark.django_db
def test_the_people_of_a_chat_come_with_names_and_the_app_can_only_narrow_them(d):
    w, policy = d.home, d.policy
    twins = [get_user_model().objects.create_user(username=f"twin{i}", first_name="Zed", last_name="Z", email=f"twin{i}@example.test") for i in (1, 2)]
    for user in (*twins, d.users["nameless"]):
        ConversationParticipant.objects.create(conversation=w.conv, user=user)
    url = reverse("messaging-participants", kwargs=CONV(w))
    person = lambda user, name: {"id": user.pk, "display_name": name}
    everyone = [person(d.users["nameless"], None), person(d.users["author"], "Author X"), person(d.users["member"], "Member X"),
                person(twins[0], "Zed Z"), person(twins[1], "Zed Z")]

    assert client_for(d.users["member"]).get(url).data == {"results": everyone}
    assert client_for(d.users["guest"]).get(url).data == {"results": everyone}
    assert client_for(d.users["stranger"]).get(url).status_code == 404
    policy.narrow = lambda **kwargs: [u for u in kwargs["participants"] if u.username in {"member", "twin1"}]
    assert client_for(d.users["member"]).get(url).data == {"results": [everyone[2], everyone[3]]}
    policy.narrow = lambda **kwargs: list(get_user_model().objects.all())  # asking for more than the chat has
    assert client_for(d.users["member"]).get(url).data == {"results": everyone}

    policy.narrow = None
    author = client_for(d.users["author"])
    status = lambda: author.get(reverse("messaging-read-status", kwargs=MSG(w))).data
    assert {row["user_id"]: row["display_name"] for row in status()["recipient_detail"]} == {
        d.users["member"].pk: "Member X", twins[0].pk: "Zed Z", twins[1].pk: "Zed Z", d.users["nameless"].pk: None}
    policy.narrow = lambda **kwargs: [u for u in kwargs["participants"] if u.username == "member"]
    assert status()["recipient_detail"] == [{"user_id": d.users["member"].pk, "display_name": "Member X", "last_read_at": None, "last_delivered_at": None}]
    policy.rights["author"] = frozenset()
    assert "recipient_detail" not in status()


@pytest.mark.django_db
def test_a_policy_without_the_optional_methods_behaves_as_before(d):
    w = d.home
    unregister_messaging_policy("access-app"); register_messaging_policy("access-app", PlainPolicy())
    messages = reverse("messaging-messages", kwargs=CONV(w))
    assert client_for(d.users["guest"]).get(messages).status_code == 404
    assert client_for(d.users["guest"]).post(messages, {"body": "x"}, format="json").status_code == 404
    assert client_for(d.users["reader"]).get(messages).status_code == 200
    assert client_for(d.users["reader"]).post(messages, {"body": "x"}, format="json").status_code == SEND_REFUSED
    member = client_for(d.users["member"])
    assert len(member.get(reverse("messaging-participants", kwargs=CONV(w))).data["results"]) == 2
    offered = member.get(reverse("messaging-announcement-mail", kwargs=CONV(w)))
    assert offered.status_code == 200 and offered.data["offered"] is False and offered.data["default"] is False
    assert member.post(messages, {"kind": "announcement", "body": "x", "send_mail": True}, format="json").status_code == 400
    assert not Message.objects.filter(conversation=w.conv, body="x").exists()


@pytest.mark.django_db
def test_a_chat_between_two_people_is_closed_to_everybody_else_whatever_the_app_says(d):
    w, outsider = d.open_direct, d.users["stranger"]
    pair = client_for(d.users["author"])
    assert pair.get(reverse("messaging-messages", kwargs=CONV(w))).status_code == 200
    assert pair.post(reverse("messaging-messages", kwargs=CONV(w)), {"body": "private"}, format="json").status_code == 201
    assert "recipient_detail" not in pair.get(reverse("messaging-read-status", kwargs=MSG(w))).data

    client, before = client_for(outsider), list(ConversationParticipant.objects.filter(conversation=w.conv).values_list("user_id", "removed_at", "last_read_at"))
    for row in (row for row in ROUTES if row[5]["deny"] == 404):
        response = call(client, row, w)
        assert response.status_code == 404, f"{row[1].upper()} {row[0]}: {response.status_code}"
    assert client.post(reverse("messaging-read-status-batch"), {"message_ids": [str(w.msg.id)]}, format="json").data == {}
    # Not even a live participant row (a wrongly provisioned one) opens it for a third person.
    ConversationParticipant.objects.create(conversation=w.conv, user=outsider)
    for name in ("messaging-messages", "messaging-conversation", "messaging-participants"):
        assert client.get(reverse(name, kwargs=CONV(w))).status_code == 404, name
    assert str(w.conv.id) not in [row["id"] for row in client.get(reverse("messaging-conversations")).data["results"]]
    assert sorted(ConversationParticipant.objects.filter(conversation=w.conv).exclude(user=outsider).values_list("user_id", "removed_at", "last_read_at")) == sorted(before)
    # The app was never asked about the direct chat, while the same person is a guest in its group chat.
    assert client.get(reverse("messaging-messages", kwargs=CONV(d.open))).status_code == 200
    kinds = {kind for _, kind in d.opening.asked}
    assert "group" in kinds and "direct" not in kinds
