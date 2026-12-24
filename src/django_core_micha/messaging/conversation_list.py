"""The list of a person's chats, in pages, with a fixed number of database calls.

Order is `last_message_at` descending with chats that have no message first, then
`created_at` descending, then `id`. A page is found by the signed position of its last
chat. A chat already listed does not come twice when new messages arrive in between;
a chat not yet listed that gets a message moves before the cursor and is not on the
later pages, so a client refetches the first page on a live `conversation_upsert`.
The last message, the person's own participant row and the name of the counterpart of
a direct chat are loaded for the whole page at once.
"""
from __future__ import annotations

import uuid

from django.core import signing
from django.db.models import F, OuterRef, Q, Subquery
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError

from . import access
from .models import ConversationParticipant, Message

CURSOR_SALT = "django_core_micha.messaging.conversation-cursor.v1"


def _position(conversation):
    return (conversation.last_message_at, conversation.created_at, conversation.id)


def encode_position(position):
    last_message_at, created_at, pk = position
    return signing.dumps({"last_message_at": last_message_at.isoformat() if last_message_at else None,
                          "created_at": created_at.isoformat(), "id": str(pk)}, salt=CURSOR_SALT, compress=True)


def decode_position(value):
    try:
        data = signing.loads(value, salt=CURSOR_SALT)
        last = parse_datetime(data["last_message_at"]) if data["last_message_at"] else None
        created = parse_datetime(data["created_at"])
        if created is None or (data["last_message_at"] and last is None):
            raise ValueError
        return last, created, uuid.UUID(data["id"])
    except Exception as exc:
        raise ValidationError({"cursor": "Invalid cursor."}) from exc


def _ordered(queryset):
    return queryset.order_by(F("last_message_at").desc(nulls_first=True), "-created_at", "-id")


def _after(queryset, position):
    last_message_at, created_at, pk = position
    older = Q(created_at__lt=created_at) | Q(created_at=created_at, id__lt=pk)
    if last_message_at is None:
        return queryset.filter((Q(last_message_at__isnull=True) & older) | Q(last_message_at__isnull=False))
    return queryset.filter(Q(last_message_at__lt=last_message_at) | (Q(last_message_at=last_message_at) & older))


def list_limit(request):
    try:
        value = int(request.query_params.get("limit", 100))
    except (TypeError, ValueError) as exc:
        raise ValidationError({"limit": "Must be an integer."}) from exc
    if not 1 <= value <= 100:
        raise ValidationError({"limit": "Must be between 1 and 100."})
    return value


def conversation_page(actor, queryset, *, limit, cursor=None):
    """`(conversations, participants_by_conversation_id, next_cursor)` for one page of
    chats `actor` is a live participant of (the queryset is already narrowed to them)."""
    newest = Message.objects.filter(conversation=OuterRef("pk")).order_by("-created_at", "-id").values("pk")[:1]
    base = queryset.annotate(last_message_pk=Subquery(newest))
    position = decode_position(cursor) if cursor else None
    kept = []
    # The app may refuse some chats of a batch; go on until the page is full or the
    # chats are used up. With everything readable this is a single round.
    while len(kept) <= limit:
        batch = list(_ordered(_after(base, position) if position else base)[: limit + 1])
        if not batch:
            break
        allowed = access.member_readable_ids(actor, batch)
        kept.extend(c for c in batch if c.pk in allowed)
        if len(batch) <= limit:
            break
        position = _position(batch[-1])
    more = len(kept) > limit
    kept = kept[:limit]
    next_cursor = encode_position(_position(kept[-1])) if more else None
    _attach_last_messages(kept)
    participants = {row.conversation_id: row for row in ConversationParticipant.objects.filter(
        user=actor, removed_at__isnull=True, conversation_id__in=[c.pk for c in kept])}
    return kept, participants, next_cursor


def _attach_last_messages(conversations):
    """Hand each chat its newest message (or None) for `serialize_last_message`."""
    wanted = [c.last_message_pk for c in conversations if c.last_message_pk]
    found = {m.pk: m for m in Message.objects.filter(pk__in=wanted).select_related("conversation__app", "sender", "poll")}
    for conversation in conversations:
        conversation.preloaded_last_message = found.get(conversation.last_message_pk)
