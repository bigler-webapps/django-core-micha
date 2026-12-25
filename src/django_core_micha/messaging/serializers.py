"""Safe API projections for the messaging domain.

These functions are deliberately the only place REST/realtime turn encrypted
model fields into response data.  They never expose ciphertext, audit rows, or
storage keys.
"""
from django.db.models import Count, Max
from rest_framework import serializers

from .access import is_closed
from .models import Conversation, Message, Poll
from .crypto import decrypt_text


class MessageInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=["chat", "announcement", "poll", "system"], default="chat")
    body = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    title = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    link_target = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    reply_to = serializers.UUIDField(required=False, allow_null=True)
    client_request_id = serializers.UUIDField(required=False, allow_null=True)
    send_mail = serializers.BooleanField(required=False, default=False)


class PollInputSerializer(serializers.Serializer):
    """Explicit scalar types so a form/multipart-encoded QueryDict body (list-valued
    per field) cannot silently corrupt `question`/`options`/`allow_multiple` the way
    a bare `dict(request.data)` would."""
    question = serializers.CharField()
    options = serializers.ListField(child=serializers.CharField(), min_length=2)
    allow_multiple = serializers.BooleanField(required=False, default=False)
    client_request_id = serializers.UUIDField(required=False, allow_null=True)


def serialize_attachment(attachment):
    # File access is always authenticated through the dedicated endpoint.
    # `filename` is the sanitized upload name (attachments.py's create_attachment) --
    # display-only, never the storage key (`blob_key` stays unexposed).
    base = f"/api/messaging/attachments/{attachment.id}/"
    return {"id": str(attachment.id), "filename": attachment.filename, "content_type": attachment.content_type,
            "byte_size": attachment.byte_size, "order": attachment.order,
            "scan_state": attachment.scan_state, "url": base,
            "thumbnail_url": f"{base}thumbnail/" if attachment.thumbnail_key else None}


def serialize_reactions(message):
    grouped = {}
    for reaction in message.reactions.all():
        grouped.setdefault(reaction.emoji, 0)
        grouped[reaction.emoji] += 1
    return [{"emoji": emoji, "count": count} for emoji, count in grouped.items()]


CONVERSATION_EXCERPT_LENGTH = 140


def display_name(user):
    """The presentational name of a person, or None. Never an e-mail address or user
    name as a fallback: names reach every reader of a chat."""
    get_full_name = getattr(user, "get_full_name", None)
    return (get_full_name().strip() if callable(get_full_name) else "") or None


def serialize_person(user):
    return {"id": user.pk, "display_name": display_name(user)}


def _serialize_sender(message):
    """Safe, presentational sender identity for message consumers.

    Email is deliberately not a fallback: messages can be visible to every
    participant in a broadcast conversation.
    """
    user = message.sender
    if user is None:
        return None
    return {"id": message.sender_id, "display_name": display_name(user)}


def sender_deleted(message):
    """The author's account was deleted: a message of a person has a sender, only a system
    message has none by itself."""
    return message.sender_id is None and message.kind != Message.Kind.SYSTEM


def _deleted_sender(message):
    """`{"sender_deleted": True}` for a message of a deleted account, else nothing: the
    answers carry the fact, so that a screen need not guess from an empty sender (a system
    message has none either). The key is absent otherwise."""
    return {"sender_deleted": True} if sender_deleted(message) else {}


def serialize_poll(poll):
    """Viewer-independent poll projection safe for REST and realtime."""
    app_key = poll.message.conversation.app.app_key
    return {
        "id": str(poll.id), "message_id": str(poll.message_id),
        "question": decrypt_text(app_key=app_key, value=poll.question),
        "allow_multiple": poll.allow_multiple, "closed_at": poll.closed_at,
        "created_by_id": poll.created_by_id,
        "options": [{
            "id": str(option.id), "text": decrypt_text(app_key=app_key, value=option.text),
            "order": option.order, "vote_count": len(option.votes.all()),
            "voters": [vote.user_id for vote in option.votes.all()],
        } for option in poll.options.all()],
    }


def _excerpt(message, app_key):
    """Beginning of a message's text, for list rows and for quotes; a poll shows its
    question. Callers decide what a deleted message shows."""
    if message.deleted_at is not None:
        return ""
    if message.kind == "poll":
        try:
            text = decrypt_text(app_key=app_key, value=message.poll.question)
        except Poll.DoesNotExist:
            text = ""
    else:
        text = decrypt_text(app_key=app_key, value=message.body)
    return (text or "")[:CONVERSATION_EXCERPT_LENGTH]


def _serialize_quote(message, app_key):
    """Short quote of the message this one answers; null when it answers nothing.
    Of a deleted message only the fact that it is deleted: no sender, no kind, no text."""
    if message.reply_to_id is None:
        return None
    answered = message.reply_to
    if answered.deleted_at is not None:
        return {"id": str(answered.id), "deleted": True, "sender_id": None, "sender": None, "kind": None, "excerpt": ""}
    return {"id": str(answered.id), "deleted": False, "sender_id": answered.sender_id,
            "sender": _serialize_sender(answered), "kind": answered.kind,
            "excerpt": _excerpt(answered, app_key), **_deleted_sender(answered)}


def _reply_stats(message):
    # A queryset-level `.annotate(reply_count=..., last_reply_at=...)` (see history.py's
    # list endpoints) sets these as real attributes on the instance, making this free;
    # single-object fetches fall back to one small aggregate query here. Either way,
    # a soft-deleted reply still counts — the row survives deletion as a tombstone, so
    # excluding it would undercount against what the thread actually renders.
    # Only a message that answers nothing opens a thread; answers to an answer show
    # in the course of the chat, not as a thread of their own.
    if message.reply_to_id is not None:
        return 0, None
    if hasattr(message, "reply_count"):
        return message.reply_count, message.last_reply_at
    agg = message.replies.aggregate(count=Count("id"), last=Max("created_at"))
    return agg["count"], agg["last"]


def serialize_message(message):
    app_key = message.conversation.app.app_key
    reply_count, last_reply_at = _reply_stats(message)
    result = {
        "id": str(message.id), "conversation_id": str(message.conversation_id),
        "sender_id": message.sender_id, "sender": _serialize_sender(message), "kind": message.kind,
        "title": decrypt_text(app_key=app_key, value=message.title),
        "body": decrypt_text(app_key=app_key, value=message.body),
        "link_target": decrypt_text(app_key=app_key, value=message.link_target),
        "reply_to_id": str(message.reply_to_id) if message.reply_to_id else None,
        "client_request_id": str(message.client_request_id) if message.client_request_id else None,
        "edited_at": message.edited_at, "deleted_at": message.deleted_at,
        "created_at": message.created_at, "attachments": [] if message.deleted_at else [serialize_attachment(a) for a in message.attachments.all()],
        "reactions": serialize_reactions(message),
        "reply_count": reply_count, "last_reply_at": last_reply_at,
        "quote": _serialize_quote(message, app_key),
        "mail_requested": message.mail_requested, "mail_recipient_count": message.mail_recipient_count,
        **_deleted_sender(message),
    }
    if message.kind == "poll":
        try:
            result["poll"] = serialize_poll(message.poll)
        except Poll.DoesNotExist:
            pass
    return result


def add_viewer_state(data, message, user):
    """Mark which reactions and which poll answers are the viewer's own.

    Deliberately separate from serialize_message/serialize_poll: this is REST-only
    and never part of a live frame, which goes to many people at once. Reads the
    prefetched reactions and votes, so it costs no query per message."""
    own = {reaction.emoji for reaction in message.reactions.all() if reaction.user_id == user.pk}
    for item in data["reactions"]:
        item["reacted"] = item["emoji"] in own
    if "poll" in data:
        data["poll"]["voted_option_ids"] = [
            str(option.id) for option in message.poll.options.all()
            if any(vote.user_id == user.pk for vote in option.votes.all())
        ]
    return data


def serialize_last_message(conversation):
    # The list of chats loads the newest message of a whole page at once and hands it
    # over as `preloaded_last_message` (None for a chat without messages).
    if hasattr(conversation, "preloaded_last_message"):
        message = conversation.preloaded_last_message
    else:
        message = conversation.messages.select_related("conversation__app", "poll", "sender").order_by("-created_at", "-id").first()
    if message is None:
        return None
    return {"id": str(message.id), "sender_id": message.sender_id, "sender": _serialize_sender(message), "kind": message.kind,
            "excerpt": _excerpt(message, conversation.app.app_key), "created_at": message.created_at,
            **_deleted_sender(message)}


def serialize_conversation_core(conversation):
    return {
        "id": str(conversation.id), "app_key": conversation.app.app_key,
        "scope_id": str(conversation.scope_id), "kind": conversation.kind,
        "title": decrypt_text(app_key=conversation.app.app_key, value=conversation.title),
        "last_message_at": conversation.last_message_at,
        "last_message": serialize_last_message(conversation), "created_at": conversation.created_at,
        "external_key": conversation.external_key,
    }


def _other_direct_user(conversation, viewer_id):
    """The counterpart of `viewer_id` in a direct conversation, or None."""
    if conversation.kind != Conversation.Kind.DIRECT:
        return None
    if conversation.user_low_id == viewer_id:
        return conversation.user_high
    if conversation.user_high_id == viewer_id:
        return conversation.user_low
    return None


def serialize_conversation(conversation, participant, viewer=None):
    """The conversation as one person sees it. `participant` is their live row, or None
    for a person without belonging (then `viewer` names them)."""
    viewer_id = participant.user_id if participant is not None else viewer.pk
    other = _other_direct_user(conversation, viewer_id)
    closed = other is None and is_closed(conversation) and viewer_id in (conversation.user_low_id, conversation.user_high_id)
    return {
        **serialize_conversation_core(conversation),
        "archived_at": participant.archived_at if participant else None,
        "muted": participant.muted if participant else False,
        "email_enabled": participant.email_enabled if participant else None,
        "push_enabled": participant.push_enabled if participant else None,
        "other_user_id": other.pk if other is not None else None,
        # The other account of this private chat was deleted: the chat is read only. The
        # key is absent otherwise.
        **({"other_user_deleted": True} if closed else {}),
    }


def serialize_conversation_row(conversation, participant, viewer=None):
    """`serialize_conversation` plus the counterpart's name of a direct chat (never an
    address); what list rows and the single conversation carry."""
    viewer_id = participant.user_id if participant is not None else viewer.pk
    other = _other_direct_user(conversation, viewer_id)
    return {**serialize_conversation(conversation, participant, viewer),
            "other_user": serialize_person(other) if other is not None else None}


def _latest_announcement(conversation):
    message = (conversation.messages.filter(kind="announcement", deleted_at__isnull=True)
               .select_related("conversation__app", "sender").order_by("-created_at", "-id").first())
    if message is None:
        return None
    app_key = conversation.app.app_key
    return {"id": str(message.id), "title": decrypt_text(app_key=app_key, value=message.title),
            "excerpt": _excerpt(message, app_key), "sender_id": message.sender_id,
            "sender": _serialize_sender(message), "created_at": message.created_at,
            **_deleted_sender(message)}


def _first_unread_message_id(conversation, participant):
    if participant is None:
        return None
    unread = conversation.messages.filter(deleted_at__isnull=True).exclude(sender_id=participant.user_id)
    if participant.last_read_at is not None:
        unread = unread.filter(created_at__gt=participant.last_read_at)
    first = unread.order_by("created_at", "id").values_list("id", flat=True).first()
    return str(first) if first else None


def serialize_conversation_detail(conversation, actor, access):
    """The conversation plus what `actor` may do in it. `access` is the result of
    `access.resolve`; the client decides nothing about rights itself."""
    from .policy import get_messaging_policy

    policy = get_messaging_policy(conversation.app.app_key)
    participant = access.participant

    def may(kind):
        return access.can_write and bool(policy.can_post(actor=actor, conversation=conversation, message_kind=kind))

    is_direct = conversation.kind == Conversation.Kind.DIRECT
    can_see_receipts = (not is_direct and access.can_read
                        and "read_receipt_detail" in policy.moderation_rights(actor=actor, conversation=conversation, message=None))
    result = {
        **serialize_conversation_row(conversation, participant, actor),
        "is_member": participant is not None,
        "member_count": None, "can_post": may("chat"), "can_announce": may("announcement"), "can_create_poll": may("poll"),
        "can_see_read_receipts": can_see_receipts,
        "last_read_at": participant.last_read_at if participant else None,
        "first_unread_message_id": None, "latest_announcement": None,
    }
    if access.can_read:
        result["member_count"] = conversation.participants.filter(removed_at__isnull=True).count()
        result["first_unread_message_id"] = _first_unread_message_id(conversation, participant)
        result["latest_announcement"] = _latest_announcement(conversation)
    else:
        # Without read access the answer carries no content of the chat.
        result["last_message"] = None
    return result
