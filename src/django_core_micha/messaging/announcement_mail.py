"""Announcements that go out by mail as well.

The app decides whether mail is offered for an announcement in a chat and under which
notification level it goes out (`announcement_mail` of its policy). Who gets the mail is
decided here once, for the number asked before sending, the number kept on the message
and the delivery itself.
"""
from __future__ import annotations

from .models import Conversation, ConversationParticipant
from .policy import AnnouncementMail, get_messaging_policy


def offer(actor, conversation):
    """The `AnnouncementMail` the app offers `actor` for an announcement in this chat, or
    None: the app says nothing, declines, names no usable level, or has not registered
    its messaging notification types."""
    check = getattr(get_messaging_policy(conversation.app.app_key), "announcement_mail", None)
    if check is None:
        return None
    result = check(actor=actor, conversation=conversation)
    if not isinstance(result, AnnouncementMail):
        return None
    if not isinstance(result.level, str) or not result.level or result.level != result.level.strip() or len(result.level) > 32:
        return None
    from django_core_micha.notifications.types import get_notification_type

    from .notifications import announcement_notification_type_key
    try:
        get_notification_type(announcement_notification_type_key(conversation.app.app_key))
    except LookupError:
        return None
    return result


def can_announce(actor, conversation, found):
    """Whether `actor` (with access `found`) may write an announcement here."""
    policy = get_messaging_policy(conversation.app.app_key)
    return found.can_write and bool(policy.can_post(actor=actor, conversation=conversation, message_kind="announcement"))


def mail_recipients(conversation, *, author, level):
    """The people an announcement of `author` goes to by mail: live participants (muted
    ones included) the app names for a message, without the author, for whom e-mail under
    `level` is possible and not switched off by their own choice (`email_enabled` False
    on their row for this chat). People who left get nothing; a direct chat goes to its
    two people alone, whatever the app names."""
    from django_core_micha.notifications.router import resolve_channels
    from django_core_micha.notifications.types import get_notification_type

    from .notifications import announcement_notification_type_key

    candidate_ids = {user.pk for user in get_messaging_policy(conversation.app.app_key).resolve_recipients(conversation=conversation, trigger="message")}
    rows = (ConversationParticipant.objects.select_related("user")
            .filter(conversation=conversation, removed_at__isnull=True, user_id__in=candidate_ids)
            .exclude(user_id=author.pk).exclude(email_enabled=False).order_by("user_id"))
    if conversation.kind == Conversation.Kind.DIRECT:
        rows = rows.filter(user_id__in=[conversation.user_low_id, conversation.user_high_id])
    ntype = get_notification_type(announcement_notification_type_key(conversation.app.app_key))
    return [row.user for row in rows if "email" in resolve_channels(ntype, row.user, override=["email"], level=level)]
