import uuid
from collections import Counter
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from django_core_micha.messaging.crypto import register_messaging_app
from django_core_micha.messaging.models import Conversation, ConversationParticipant, Message, MessagingApp, MessagingScope
from django_core_micha.messaging.notifications import (announcement_notification_type_key, message_link,
                                                        messaging_notification_type_key, notify_announcement_mail,
                                                        notify_message, register_messaging_notification_type)
from django_core_micha.messaging.policy import AnnouncementMail, MembershipSnapshot, register_messaging_policy, unregister_messaging_policy
from django_core_micha.notifications.delivery import EmailOutcome
from django_core_micha.notifications.models import (Notification, NotificationCategoryChannelPreference, NotificationDelivery,
                                                     NotificationPreference, PushSubscription)
from django_core_micha.notifications.views import NotificationPreferenceView

TEXT = ("Bring a packed lunch and warm clothes. " * 8).strip()  # longer than a list excerpt; the API trims text
APP, BARE = "mail-app", "mail-bare-app"
NAMES = ("author", "alpha", "beta", "gamma", "delta", "epsilon", "eta", "zeta", "guest", "viewer", "outsider")


class Bare:
    def __init__(self): self.recipients = []
    def can_open_direct(self, **kwargs): return True
    def can_view_conversation(self, **kwargs): return kwargs["actor"].username != "outsider"
    def can_post(self, **kwargs): return not (kwargs["actor"].username == "viewer" and kwargs["message_kind"] == "announcement")
    def moderation_rights(self, **kwargs): return frozenset()
    def resolve_recipients(self, **kwargs): return self.recipients
    def provision_membership(self, **kwargs): return MembershipSnapshot([])
    def validate_scope(self, **kwargs): return {}


class Policy(Bare):
    mail = AnnouncementMail(level="news", default=True)
    def announcement_mail(self, **kwargs): return self.mail


class LinkPolicy(Policy):
    answer = None
    def __init__(self): super().__init__(); self.calls = []
    def message_link(self, *, conversation, message):
        self.calls.append((conversation, message))
        if isinstance(self.answer, Exception): raise self.answer
        return self.answer(conversation, message) if callable(self.answer) else self.answer


@pytest.fixture
def d(db, settings, monkeypatch, django_capture_on_commit_callbacks):
    """author: e-mail opted in like everybody else, so only the rule keeps them out of the mail.
    alpha: mail and push. beta: muted. gamma: chose against mails of the level. delta: no address.
    epsilon: left. eta: chose mails of the level only. zeta: live member the app does not name.
    guest: named by the app but not a member. viewer: may not announce."""
    settings.ROOT_URLCONF = "django_core_micha.api_urls"
    mails, pushes, frames = [], [], []
    monkeypatch.setattr("django_core_micha.notifications.dispatch._send_email", lambda **kw: mails.append(kw) or {kw["users"][0].id: EmailOutcome.ACCEPTED})
    monkeypatch.setattr("django_core_micha.notifications.dispatch._send_push", lambda **kw: pushes.append(kw))
    monkeypatch.setattr("django_core_micha.messaging.realtime.push_to_users", lambda users, frame: frames.append(frame))
    with override_settings(MESSAGING_KEYRINGS={key: [Fernet.generate_key().decode()] for key in (APP, BARE)}):
        for key in (APP, BARE): register_messaging_app(key)
        register_messaging_notification_type(APP)  # the bare app never registers its types
        users = {name: get_user_model().objects.create_user(username=name, first_name=name.title(), last_name="X",
                                                            email="" if name == "delta" else f"{name}@example.test") for name in NAMES}
        conversations = {}
        for key in (APP, BARE):
            app = MessagingApp.objects.create(app_key=key, keyset_id="test")
            scope = MessagingScope.objects.create(app=app, kind="global")
            conversations[key] = Conversation.objects.create(app=app, scope=scope, kind="group")
        conv = conversations[APP]
        for name in ("author", "alpha", "beta", "gamma", "delta", "epsilon", "eta", "zeta", "viewer"):
            ConversationParticipant.objects.create(conversation=conv, user=users[name])
        ConversationParticipant.objects.create(conversation=conversations[BARE], user=users["author"])
        ConversationParticipant.objects.filter(conversation=conv, user=users["beta"]).update(muted=True)
        ConversationParticipant.objects.filter(conversation=conv, user=users["epsilon"]).update(removed_at=timezone.now())
        for name, push in (("author", False), ("alpha", True), ("beta", False), ("gamma", False), ("delta", False), ("epsilon", False), ("zeta", False), ("guest", False)):
            NotificationPreference.objects.create(user=users[name], email_opt_in=True, push_opt_in=push)
        PushSubscription.objects.create(user=users["alpha"], endpoint="https://push.test/alpha", p256dh="k", auth="a")
        NotificationCategoryChannelPreference.objects.create(user=users["gamma"], category="news", channel="email", enabled=False)
        NotificationCategoryChannelPreference.objects.create(user=users["eta"], category="news", channel="email", enabled=True)
        policy = Policy()
        policy.recipients = [users[name] for name in ("author", "alpha", "beta", "gamma", "delta", "epsilon", "eta", "guest", "viewer")]
        register_messaging_policy(APP, policy); register_messaging_policy(BARE, Policy())
        yield SimpleNamespace(users=users, conv=conv, bare=conversations[BARE], policy=policy, mails=mails, pushes=pushes,
                              frames=frames, capture=django_capture_on_commit_callbacks)
    for key in (APP, BARE): unregister_messaging_policy(key)


def client_for(user):
    client = APIClient(); client.force_authenticate(user)
    return client


def messages_url(conversation):
    return reverse("messaging-messages", kwargs={"conversation_id": conversation.id})


def send(d, who="author", conversation=None, send_mail=True, **fields):
    body = {"kind": "announcement", "title": "Trip", "body": TEXT, **fields}
    if send_mail is not None: body["send_mail"] = send_mail
    with d.capture(execute=True):
        return client_for(d.users[who]).post(messages_url(conversation or d.conv), body, format="json")


def names(entries):
    return Counter(entry["users"][0].username for entry in entries)


def use(d, policy):
    unregister_messaging_policy(APP); policy.recipients = d.policy.recipients
    register_messaging_policy(APP, policy); d.policy = policy


def notifications(key):
    return Notification.objects.filter(notification_type=key)


def default_link(d): return f"/messaging/conversations/{d.conv.id}/"


@pytest.mark.django_db
def test_an_announcement_with_mail_goes_once_to_each_right_person_under_the_level(d):
    response = send(d)

    assert response.status_code == 201
    assert (response.data["mail_requested"], response.data["mail_recipient_count"]) == (True, 3)
    # alpha (also a usual recipient), beta (muted) and eta (chose mails of this level only): one mail each.
    assert names(d.mails) == {"alpha": 1, "beta": 1, "eta": 1}
    assert {(m["title"], m["body"], m["url"]) for m in d.mails} == {("Trip", TEXT, default_link(d))}
    # The usual notification carries push only, to the usual (unmuted) people.
    assert names(d.pushes) == {"alpha": 1}
    mail_note = notifications(announcement_notification_type_key(APP)).get()
    assert set(mail_note.recipients.values_list("user__username", flat=True)) == {"alpha", "beta", "eta"}
    assert set(NotificationDelivery.objects.filter(recipient__notification=mail_note).values_list("channel", flat=True)) == {"email"}
    assert mail_note.content["params"] == {"message_id": response.data["id"]}
    assert "Trip" not in str(mail_note.content) and "packed lunch" not in str(mail_note.content)
    usual = notifications(messaging_notification_type_key(APP)).get()
    assert set(usual.recipients.values_list("user__username", flat=True)) == {"alpha", "gamma", "delta", "eta", "viewer"}
    assert set(NotificationDelivery.objects.filter(recipient__notification=usual).values_list("channel", flat=True)) == {"push"}
    # The message keeps the choice and the number, in every projection.
    row = Message.objects.get(pk=response.data["id"])
    assert (row.mail_requested, row.mail_recipient_count) == (True, 3)
    client = client_for(d.users["alpha"])
    single = client.get(reverse("messaging-message", kwargs={"message_id": row.pk})).data
    listed = client.get(messages_url(d.conv)).data["results"][0]
    live = next(f for f in d.frames if f["type"] == "message")["message"]
    for projection in (single, listed, live):
        assert (projection["mail_requested"], projection["mail_recipient_count"]) == (True, 3)


@pytest.mark.django_db
def test_without_mail_an_announcement_arrives_like_any_message(d):
    omitted = send(d, send_mail=None)
    assert (omitted.data["mail_requested"], omitted.data["mail_recipient_count"]) == (False, 0)
    assert not notifications(announcement_notification_type_key(APP)).exists()
    assert names(d.mails) == {"alpha": 1, "gamma": 1} and names(d.pushes) == {"alpha": 1}
    assert set(notifications(messaging_notification_type_key(APP)).get().recipients.values_list("user__username", flat=True)) == {"alpha", "gamma", "delta", "eta", "viewer"}

    explicit = send(d, send_mail=False)
    assert (explicit.data["mail_requested"], explicit.data["mail_recipient_count"]) == (False, 0)
    assert names(d.mails) == {"alpha": 2, "gamma": 2}

    chat = client_for(d.users["author"]).post(messages_url(d.conv), {"body": "plain"}, format="json").data
    old = Message.objects.create(conversation=d.conv, sender=d.users["author"], kind="announcement", body="from before")
    old_row = client_for(d.users["alpha"]).get(reverse("messaging-message", kwargs={"message_id": old.pk})).data
    for projection in (chat, old_row):
        assert (projection["mail_requested"], projection["mail_recipient_count"]) == (None, None)
    assert Message.objects.get(pk=chat["id"]).mail_requested is None


@pytest.mark.django_db
def test_the_number_before_sending_is_the_number_that_is_kept_and_mailed(d):
    url = reverse("messaging-announcement-mail", kwargs={"conversation_id": d.conv.id})
    author = client_for(d.users["author"])

    assert author.get(url).data == {"offered": True, "default": True, "recipient_count": 3}
    assert not Message.objects.filter(conversation=d.conv).exists() and not d.mails
    NotificationCategoryChannelPreference.objects.create(user=d.users["beta"], category="news", channel="email", enabled=False)
    assert author.get(url).data["recipient_count"] == 2
    response = send(d)
    assert response.data["mail_recipient_count"] == 2 and names(d.mails) == {"alpha": 1, "eta": 1}

    d.policy.mail = AnnouncementMail(level="news")
    assert author.get(url).data["default"] is False
    # Another level, another choice: gamma and beta now count (no choice against "other"), eta does not.
    d.policy.mail = AnnouncementMail(level="other")
    assert author.get(url).data == {"offered": True, "default": False, "recipient_count": 3}
    d.mails.clear()
    other = send(d)
    assert other.data["mail_recipient_count"] == 3 and names(d.mails) == {"alpha": 1, "beta": 1, "gamma": 1}
    d.policy.mail = None
    offered = author.get(url)
    assert offered.status_code == 200 and offered.data["offered"] is False and offered.data["default"] is False
    assert client_for(d.users["viewer"]).get(url).status_code == 403
    assert client_for(d.users["outsider"]).get(url).status_code == 404


@pytest.mark.django_db
def test_mail_is_refused_where_it_is_not_offered_or_for_another_kind(d):
    author = client_for(d.users["author"])
    assert author.post(messages_url(d.conv), {"body": "x", "send_mail": True}, format="json").status_code == 400
    d.policy.mail = None
    assert send(d).status_code == 400
    bare_url = reverse("messaging-announcement-mail", kwargs={"conversation_id": d.bare.id})
    # The app offers mail but never registered its messaging notification types.
    assert author.get(bare_url).data["offered"] is False
    assert send(d, conversation=d.bare).status_code == 400
    assert not Message.objects.exists() and not d.mails
    assert send(d, conversation=d.bare, send_mail=None).status_code == 201
    assert send(d, send_mail=None).status_code == 201
    assert Message.objects.count() == 2


@pytest.mark.django_db
def test_the_same_request_id_sent_twice_sends_one_mail(d):
    request_id = str(uuid.uuid4())
    first = send(d, client_request_id=request_id)
    second = send(d, client_request_id=request_id)

    assert (first.status_code, second.status_code) == (201, 200) and first.data["id"] == second.data["id"]
    assert names(d.mails) == {"alpha": 1, "beta": 1, "eta": 1}
    assert notifications(announcement_notification_type_key(APP)).count() == 1
    # Even the delivery itself, called again for the same message, sends nothing new.
    notify_announcement_mail(message=Message.objects.get(pk=first.data["id"]), level="news",
                             recipients=[d.users["alpha"], d.users["beta"], d.users["eta"]])
    assert names(d.mails) == {"alpha": 1, "beta": 1, "eta": 1}


@pytest.mark.django_db
def test_somebody_who_left_before_the_mail_is_sent_gets_none_and_the_author_never(d):
    with d.capture(execute=False) as callbacks:
        response = client_for(d.users["author"]).post(messages_url(d.conv), {"kind": "announcement", "title": "Trip", "body": TEXT, "send_mail": True}, format="json")
    assert response.status_code == 201 and callbacks and not d.mails
    ConversationParticipant.objects.filter(conversation=d.conv, user=d.users["beta"]).update(removed_at=timezone.now())
    for callback in callbacks: callback()

    # Stored as three, but who left before the mail is sent gets none; the author never gets it.
    assert names(d.mails) == {"alpha": 1, "eta": 1}
    assert response.data["mail_recipient_count"] == 3
    assert not {"author", "beta", "epsilon", "guest", "zeta", "delta", "gamma"} & set(names(d.mails))


@pytest.mark.django_db
def test_somebody_who_switched_the_mail_off_before_it_is_sent_gets_none(d):
    with d.capture(execute=False) as callbacks:
        client_for(d.users["author"]).post(messages_url(d.conv), {"kind": "announcement", "title": "Trip", "body": TEXT, "send_mail": True}, format="json")
    ConversationParticipant.objects.filter(conversation=d.conv, user=d.users["beta"]).update(email_enabled=False)
    for callback in callbacks: callback()

    assert names(d.mails) == {"alpha": 1, "eta": 1}


@pytest.mark.django_db
def test_somebody_who_left_before_the_message_is_sent_gets_no_mail(d):
    ConversationParticipant.objects.filter(conversation=d.conv, user=d.users["beta"]).update(removed_at=timezone.now())
    response = send(d)

    assert response.data["mail_recipient_count"] == 2 and names(d.mails) == {"alpha": 1, "eta": 1}


@pytest.mark.django_db
def test_a_person_who_switched_the_mail_of_this_chat_off_gets_no_announcement_mail(d):
    rows = ConversationParticipant.objects.filter(conversation=d.conv)
    rows.filter(user=d.users["alpha"]).update(email_enabled=False)
    rows.filter(user=d.users["beta"]).update(email_enabled=True)  # None (eta) and True behave as before
    url = reverse("messaging-announcement-mail", kwargs={"conversation_id": d.conv.id})

    assert client_for(d.users["author"]).get(url).data["recipient_count"] == 2
    response = send(d)
    assert response.data["mail_recipient_count"] == 2 and names(d.mails) == {"beta": 1, "eta": 1}


@pytest.mark.django_db
def test_the_mail_recipients_are_computed_once_and_the_stored_number_is_the_people_mailed(d, monkeypatch):
    from django_core_micha.messaging import announcement_mail
    calls, real = [], announcement_mail.mail_recipients
    monkeypatch.setattr(announcement_mail, "mail_recipients", lambda *args, **kwargs: calls.append(1) or real(*args, **kwargs))
    with d.capture(execute=False) as callbacks:
        response = client_for(d.users["author"]).post(messages_url(d.conv), {"kind": "announcement", "title": "Trip", "body": TEXT, "send_mail": True}, format="json")
    for callback in callbacks: callback()

    assert len(calls) == 1
    assert response.data["mail_recipient_count"] == sum(names(d.mails).values()) == 3
    assert names(d.mails) == {"alpha": 1, "beta": 1, "eta": 1}


@pytest.mark.django_db
def test_a_chat_between_two_people_goes_to_those_two_alone_by_push_and_by_mail(d):
    from django_core_micha.messaging.announcement_mail import mail_recipients
    from django_core_micha.messaging.services import resolve_live_recipients
    author, alpha, gamma = d.users["author"], d.users["alpha"], d.users["gamma"]
    direct = Conversation.objects.create(app=d.conv.app, scope=d.conv.scope, kind="direct", user_low=author, user_high=alpha)
    for user in (author, alpha, gamma):  # gamma is a stray third row, and the app names everybody
        ConversationParticipant.objects.create(conversation=direct, user=user)

    assert resolve_live_recipients(conversation=direct, sender=author) == [alpha]
    assert {user.pk for user in resolve_live_recipients(conversation=direct)} == {author.pk, alpha.pk}
    assert mail_recipients(direct, author=author, level="news") == [alpha]
    response = send(d, conversation=direct)
    assert response.data["mail_recipient_count"] == 1 and names(d.mails) == {"alpha": 1}
    assert set(notifications(messaging_notification_type_key(APP)).get().recipients.values_list("user__username", flat=True)) == {"alpha"}


@pytest.mark.django_db
def test_a_failing_mail_leaves_the_message_and_the_push_and_a_failing_push_still_lets_the_mail_go(d, monkeypatch):
    def boom(**kwargs): raise RuntimeError("down")
    with monkeypatch.context() as failing_mail:
        failing_mail.setattr("django_core_micha.messaging.notifications.notify_announcement_mail", boom)
        response = send(d)

    assert response.status_code == 201 and Message.objects.filter(pk=response.data["id"]).exists()
    assert not d.mails and names(d.pushes) == {"alpha": 1}
    assert notifications(messaging_notification_type_key(APP)).exists()

    d.pushes.clear()
    with monkeypatch.context() as failing_push:
        failing_push.setattr("django_core_micha.messaging.notifications.notify_message", boom)
        again = send(d)
    assert again.status_code == 201 and Message.objects.filter(pk=again.data["id"]).exists()
    assert names(d.mails) == {"alpha": 1, "beta": 1, "eta": 1} and not d.pushes


@pytest.mark.django_db
def test_an_app_without_an_announcement_mail_method_offers_no_mail(d):
    use(d, Bare())
    url = reverse("messaging-announcement-mail", kwargs={"conversation_id": d.conv.id})

    assert client_for(d.users["author"]).get(url).data == {"offered": False, "default": False, "recipient_count": 0}
    assert send(d).status_code == 400
    assert not Message.objects.exists()
    plain = send(d, send_mail=None)
    assert plain.status_code == 201 and plain.data["mail_requested"] is False and not notifications(announcement_notification_type_key(APP)).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("level", [" news", "news ", "   ", "\tnews"])
def test_a_level_that_is_blank_or_padded_is_not_usable(d, level):
    d.policy.mail = AnnouncementMail(level=level)

    assert client_for(d.users["author"]).get(reverse("messaging-announcement-mail", kwargs={"conversation_id": d.conv.id})).data["offered"] is False
    assert send(d).status_code == 400 and not d.mails


@pytest.mark.django_db
def test_the_mail_has_the_title_as_subject_and_the_whole_text(d):
    send(d, title="Line one\nLine two")
    send(d, title=None)

    assert [(m["title"], m["body"]) for m in d.mails if m["users"][0].username == "alpha"] == [("Line one Line two", TEXT), ("Author X", TEXT)]


@pytest.mark.django_db
def test_notifications_use_the_address_the_app_names_and_otherwise_the_present_one(d):
    send(d)
    assert {n.content["link"] for n in Notification.objects.all()} == {default_link(d)}
    assert {m["url"] for m in d.mails} == {default_link(d)} and {p["url"] for p in d.pushes} == {default_link(d)}

    Notification.objects.all().delete(); d.mails.clear(); d.pushes.clear()
    policy = LinkPolicy()
    policy.answer = lambda conversation, message: f"/events/{conversation.id}/chat/" + (f"?m={message.id}" if message else "")
    use(d, policy)
    response = send(d)
    expected = f"/events/{d.conv.id}/chat/?m={response.data['id']}"
    assert {n.content["link"] for n in Notification.objects.all()} == {expected} and Notification.objects.count() == 2
    assert {m["url"] for m in d.mails} == {expected} and {p["url"] for p in d.pushes} == {expected}
    assert policy.calls and all(call[0].pk == d.conv.pk and str(call[1].pk) == response.data["id"] for call in policy.calls)
    assert message_link(d.conv) == f"/events/{d.conv.id}/chat/" and policy.calls[-1] == (d.conv, None)


@pytest.mark.django_db
def test_the_settings_list_shows_the_new_message_type_and_not_the_announcement_type(d):
    request = APIRequestFactory().get("/notifications/preferences/")
    force_authenticate(request, user=d.users["alpha"])
    response = NotificationPreferenceView.as_view()(request)

    keys = [row["key"] for row in response.data["notification_types"]]
    assert messaging_notification_type_key(APP) in keys
    assert announcement_notification_type_key(APP) not in keys


@pytest.mark.django_db
@pytest.mark.parametrize("answer,kept", [
    (None, False), ("", False), ("https://evil.example/x", False), ("//evil.example/x", False), ("events/no-slash", False),
    ("/a\nb", False), ("/a\\b", False), (42, False), (RuntimeError("boom"), False), ("/events/1/?x=1#y", True)])
def test_an_answer_that_is_not_a_path_of_this_site_falls_back_to_the_present_address(d, answer, kept):
    policy = LinkPolicy(); policy.answer = answer
    use(d, policy)
    message = Message.objects.create(conversation=d.conv, sender=d.users["author"], kind="announcement", title="T", body="B")
    expected = answer if kept else default_link(d)

    assert notify_message(message=message, recipients=[d.users["alpha"]]).content["link"] == expected
    assert notify_announcement_mail(message=message, recipients=[d.users["alpha"]], level="news").content["link"] == expected
