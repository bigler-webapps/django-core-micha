"""Cursor paging over the messages of one conversation.

Every position is the signed `(created_at, id)` pair of a message; order and
comparison always use both, so messages with the same time are neither skipped
nor repeated at a page border. The number of database calls of a page does not
depend on how many messages it holds.
"""
from __future__ import annotations

import uuid

from django.core import signing
from django.db.models import Count, Max, Q
from rest_framework.exceptions import NotFound, ValidationError

CURSOR_SALT = "django_core_micha.messaging.cursor.v1"
POSITION_PARAMS = ("before", "after", "around")


def encode_cursor(value):
    return signing.dumps(value, salt=CURSOR_SALT, compress=True)


def cursor_for(message):
    return encode_cursor({"created_at": message.created_at.isoformat(), "id": str(message.id)})


def decode_cursor(value, field="cursor"):
    if not value:
        return None
    try:
        result = signing.loads(value, salt=CURSOR_SALT)
        if not isinstance(result, dict) or set(result) != {"created_at", "id"}:
            raise ValueError
        return result
    except Exception as exc:
        raise ValidationError({field: "Invalid cursor."}) from exc


def page_limit(request):
    try:
        value = int(request.query_params.get("limit", 50))
    except (TypeError, ValueError) as exc:
        raise ValidationError({"limit": "Must be an integer."}) from exc
    if not 1 <= value <= 100:
        raise ValidationError({"limit": "Must be between 1 and 100."})
    return value


def with_reply_count(queryset):
    """Free `reply_count`/`last_reply_at` on serialize_message for a list endpoint —
    a soft-deleted reply row still counts, so no filter narrows the `replies` join.
    An aggregate annotate() forces a GROUP BY, which silently drops Message.Meta's
    default ordering (QuerySet.ordered goes False — Django only auto-applies default
    ordering when query.group_by is None) — re-assert it explicitly or pagination
    cursors (and plain list order) become undefined, most visibly on Postgres where a
    GROUP BY with no ORDER BY has no guaranteed row order at all."""
    return queryset.annotate(reply_count=Count("replies", distinct=True), last_reply_at=Max("replies__created_at")).order_by("created_at", "id")


def decorate(queryset):
    """Everything serialize_message and the viewer state read, loaded in bulk: the
    answered message with its sender and poll (for the quote), files, reactions and
    poll votes."""
    return with_reply_count(
        queryset.select_related("conversation__app", "sender", "reply_to__sender", "reply_to__poll")
        .prefetch_related("attachments", "reactions", "poll__options__votes")
    )


def paginate_rows(request, queryset):
    """Legacy forward paging: oldest first, `?cursor=` is exclusive."""
    limit, cursor = page_limit(request), decode_cursor(request.query_params.get("cursor"))
    if cursor:
        queryset = _after(queryset, cursor)
    rows = list(queryset[: limit + 1])
    next_cursor = None
    if len(rows) > limit:
        rows.pop()
        next_cursor = cursor_for(rows[-1])
    return rows, next_cursor


def requested_position(request):
    """Return `(mode, value)` for the position parameters, or `(None, None)` when the
    caller uses none of them (the unchanged forward listing)."""
    params = request.query_params
    found = []
    if params.get("latest") == "true":
        found.append(("latest", None))
    found.extend((name, params[name]) for name in POSITION_PARAMS if params.get(name))
    if len(found) > 1:
        raise ValidationError({"detail": "Use at most one of latest, before, after and around."})
    if found and params.get("cursor"):
        raise ValidationError({"cursor": "Cannot be combined with latest, before, after or around."})
    return found[0] if found else (None, None)


def _key(message):
    return {"created_at": message.created_at, "id": message.id}


def _before(queryset, key):
    return queryset.filter(Q(created_at__lt=key["created_at"]) | Q(created_at=key["created_at"], id__lt=key["id"]))


def _after(queryset, key):
    return queryset.filter(Q(created_at__gt=key["created_at"]) | Q(created_at=key["created_at"], id__gt=key["id"]))


def _newest_first(queryset, count):
    return list(queryset.order_by("-created_at", "-id")[:count])


def _oldest_first(queryset, count):
    return list(queryset.order_by("created_at", "id")[:count])


def build_page(mode, value, *, all_messages, include_replies, limit):
    """One page of `mode` (latest, before, after, around) over the undecorated
    queryset of a conversation's messages. Rows come back oldest first."""
    visible = all_messages if include_replies else all_messages.filter(reply_to__isnull=True)
    if mode == "around":
        return _around(value, all_messages=all_messages, visible=visible, include_replies=include_replies, limit=limit)
    cursor = decode_cursor(value, mode) if value else None
    if mode == "after":
        rows = _oldest_first(_after(decorate(visible), cursor), limit + 1)
        has_newer = len(rows) > limit
        rows = rows[:limit]
        if rows:
            has_older = _before(visible, _key(rows[0])).exists()
        else:
            has_older = _before(visible, cursor).exists()
    else:
        source = _before(decorate(visible), cursor) if mode == "before" else decorate(visible)
        rows = _newest_first(source, limit + 1)
        has_older = len(rows) > limit
        rows = rows[:limit][::-1]
        if mode == "latest":
            has_newer = False
        elif rows:
            has_newer = _after(visible, _key(rows[-1])).exists()
        else:
            has_newer = _after(visible, cursor).exists()
    if rows:
        older_cursor = cursor_for(rows[0]) if has_older else None
        newer_cursor = cursor_for(rows[-1])
    else:
        older_cursor = value if mode == "after" and has_older else None
        newer_cursor = value if mode == "after" or (mode == "before" and has_newer) else None
    return {"rows": rows, "older_cursor": older_cursor, "newer_cursor": newer_cursor, "has_older": has_older, "has_newer": has_newer}


def _around(value, *, all_messages, visible, include_replies, limit):
    try:
        target_id = uuid.UUID(str(value))
    except ValueError as exc:
        raise ValidationError({"around": "Must be a message id."}) from exc
    target = decorate(all_messages).filter(pk=target_id).first()
    if target is None:
        raise NotFound()
    if target.reply_to_id is not None and not include_replies:
        raise ValidationError({"around": "An answer can only be asked for with include_replies=true."})
    key = _key(target)
    older = _newest_first(_before(decorate(visible), key), limit)
    newer = _oldest_first(_after(decorate(visible), key), limit)
    # The message sits in the middle; a side with fewer messages leaves its share
    # to the other side, so the page is as full as the history allows.
    want_older = (limit - 1) // 2
    want_newer = limit - 1 - want_older
    take_older = min(len(older), want_older + max(0, want_newer - len(newer)))
    take_newer = min(len(newer), want_newer + max(0, want_older - len(older)))
    rows = older[:take_older][::-1] + [target] + newer[:take_newer]
    has_older, has_newer = len(older) > take_older, len(newer) > take_newer
    return {"rows": rows, "older_cursor": cursor_for(rows[0]) if has_older else None, "newer_cursor": cursor_for(rows[-1]),
            "has_older": has_older, "has_newer": has_newer}
