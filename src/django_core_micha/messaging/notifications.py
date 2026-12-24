"""Per-app registration and delivery recipe for messaging notifications."""
import logging
from datetime import timedelta

from django.utils import timezone

from django_core_micha.notifications.api import notify
from django_core_micha.notifications.types import NotificationType, get_notification_type, register_notification_type
from .crypto import decrypt_text
from .notification_texts import (
    ANNOUNCEMENT_MAIL_BODY_KEY,
    ANNOUNCEMENT_MAIL_TITLE_KEY,
    NEW_MESSAGE_BODY_HIDDEN_KEY,
    NEW_MESSAGE_BODY_KEY_BY_KIND,
    NEW_MESSAGE_SETTINGS_LABEL_KEY,
    NEW_MESSAGE_TITLE_KEY,
    NEW_MESSAGE_TITLE_UNKNOWN_SENDER_KEY,
    register_messaging_notification_texts,
)
from .policy import get_messaging_policy
from .serializers import CONVERSATION_EXCERPT_LENGTH, _serialize_sender

logger = logging.getLogger(__name__)


def messaging_notification_type_key(app_key):
    return f"{app_key}.messaging.new_message"


def announcement_notification_type_key(app_key):
    return f"{app_key}.messaging.announcement"


def register_messaging_notification_type(app_key):
    """Register an app-owned messaging event types from that app's ``ready()``: the
    new-message type and, next to it, the one an announcement sent by mail travels under.

    dcm never performs this registration implicitly: the consuming app owns its
    event key and delivery semantics. Returns the new-message type.
    """
    register_messaging_notification_texts()
    registered = []
    for key, label_key, settings_listed in (
            (messaging_notification_type_key(app_key), NEW_MESSAGE_SETTINGS_LABEL_KEY, True),
            # The level passed to notify() decides, so a row for it would have no effect.
            (announcement_notification_type_key(app_key), None, False)):
        try:
            registered.append(get_notification_type(key))
        except LookupError:
            notification_type = NotificationType(
                key=key, category="messaging", mode="event", resolution="user-done",
                # NOTIF-26: active-only reach -- messaging must reach the user (email/push,
                # the user's own choice of which), never merely wait in a passive surface.
                # feed_visible is now derived from reach (see NotificationType.feed_visible);
                # active-only correctly derives to feed-hidden, matching the previous
                # explicit feed_visible=False.
                active=True, passive=False,
                label_key=label_key, settings_listed=settings_listed,
            )
            register_notification_type(notification_type)
            registered.append(notification_type)
    return registered[0]


def message_link(conversation, message=None):
    """Where the app says a chat (or one message of it) is found; the address of the
    chat in the core when it says nothing, or anything that is not a path of this site."""
    default = f"/messaging/conversations/{conversation.id}/"
    check = getattr(get_messaging_policy(conversation.app.app_key), "message_link", None)
    if check is None:
        return default
    try:
        link = check(conversation=conversation, message=message)
    except Exception:
        logger.exception("Messaging link of the app failed for conversation %s", conversation.pk)
        return default
    if (isinstance(link, str) and link.startswith("/") and not link.startswith("//")
            and "\\" not in link and not any(ord(char) < 32 or ord(char) == 127 for char in link)):
        return link
    return default


def _truncate_excerpt(text):
    """Cut ``text`` to the shared preview length with a trailing ellipsis, so a long
    push body is deliberately clipped by the product, not silently by the OS."""

    if len(text) <= CONVERSATION_EXCERPT_LENGTH:
        return text
    return text[: CONVERSATION_EXCERPT_LENGTH - 1].rstrip() + "…"


def _message_body_kind(message, decrypted_body):
    """Which body template a message needs -- mirrors ``serializers.serialize_last_message``'s
    per-kind/soft-delete handling, one level down (push text instead of list excerpt)."""

    if message.deleted_at is not None:
        return "deleted"
    if message.kind == message.Kind.POLL:
        return "poll"
    if message.kind == message.Kind.ANNOUNCEMENT:
        return "announcement"
    if message.kind == message.Kind.SYSTEM:
        return "system"
    if not decrypted_body.strip() and message.attachments.exists():
        return "attachment"
    return "chat"


def notify_message(*, message, recipients, channels=None):
    """Send the safe durable projection; sensitive preview data stays transient.
    `channels` narrows the delivery (an announcement that goes out by mail sends only
    push here, the mail travels under its own type).

    Title is the sender's name, body is the message text itself (or a translated
    per-kind fallback for content that has no text of its own) -- per the operator's
    2026-08-04 ruling on MSG-13. ``content["params"]`` (durable, persisted on the
    ``Notification`` row) carries only ``message_id``; sender name and message text
    live in ``transient`` only, which ``notify()`` never persists.
    """
    app_key = message.conversation.app.app_key
    key = messaging_notification_type_key(app_key)
    try:
        get_notification_type(key)
    except LookupError:
        # An app which has not opted in has no messaging notification type.
        return None

    register_messaging_notification_texts()

    sender = _serialize_sender(message)
    sender_name = sender["display_name"] if sender else None
    title_key = NEW_MESSAGE_TITLE_KEY if sender_name else NEW_MESSAGE_TITLE_UNKNOWN_SENDER_KEY

    decrypted_body = "" if message.deleted_at is not None else (decrypt_text(app_key=app_key, value=message.body) or "")
    body_kind = _message_body_kind(message, decrypted_body)
    body_key = NEW_MESSAGE_BODY_KEY_BY_KIND[body_kind]

    transient = {}
    if sender_name:
        transient["sender"] = sender_name
    if body_kind == "chat":
        transient["excerpt"] = _truncate_excerpt(decrypted_body)

    return notify(
        type=key, recipients=recipients, notifiable=message, channels=channels,
        content={
            "title_key": title_key,
            "body_key": body_key,
            "hidden_body_key": NEW_MESSAGE_BODY_HIDDEN_KEY,
            "require_registered_text": True,
            "link": message_link(message.conversation, message),
            "params": {"message_id": str(message.id)},
        },
        transient=transient,
        expires_at=timezone.now() + timedelta(days=30),
    )


def notify_announcement_mail(*, message, recipients, level):
    """Mail an announcement, with its title and whole text, to `recipients` under the
    notification category `level`. Title and text travel only as transient values, never
    in the stored content. Sending the same message twice sends one mail per person."""
    app_key = message.conversation.app.app_key
    key = announcement_notification_type_key(app_key)
    try:
        get_notification_type(key)
    except LookupError:
        return None
    if not recipients:
        return None

    register_messaging_notification_texts()
    title = " ".join((decrypt_text(app_key=app_key, value=message.title) or "").split())
    text = decrypt_text(app_key=app_key, value=message.body) or ""
    sender = _serialize_sender(message)
    sender_name = sender["display_name"] if sender else None

    transient = {}
    if title:
        title_key = ANNOUNCEMENT_MAIL_TITLE_KEY
        transient["announcement_title"] = title
    elif sender_name:
        title_key = NEW_MESSAGE_TITLE_KEY
        transient["sender"] = sender_name
    else:
        title_key = NEW_MESSAGE_TITLE_UNKNOWN_SENDER_KEY
    if text.strip():
        body_key = ANNOUNCEMENT_MAIL_BODY_KEY
        transient["announcement_text"] = text
    else:
        body_key = NEW_MESSAGE_BODY_KEY_BY_KIND["announcement"]

    return notify(
        type=key, recipients=recipients, notifiable=message, channels=["email"], level=level,
        content={
            "title_key": title_key,
            "body_key": body_key,
            "require_registered_text": True,
            "link": message_link(message.conversation, message),
            "params": {"message_id": str(message.id)},
        },
        transient=transient,
        expires_at=timezone.now() + timedelta(days=30),
    )
