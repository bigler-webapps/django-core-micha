"""The one access rule of the messaging part.

Every way into a chat (views and services: messages, single message, thread,
files, polls, reactions, receipts, config, people) asks this module, so access
without belonging cannot open more than meant.

- A person with a live participant row is a member: `can_view_conversation` of
  the app decides, as before.
- A person without a live row in a chat that is not direct, for whom the app
  answers `has_access_without_membership`, is a guest: may read and write, and
  never becomes a member by it.
- Any other person without a live row may read when `can_view_conversation`
  says so, and write nothing.
- A direct chat belongs to its two people alone: the app is never asked about
  access without belonging, and nobody else gets anything, whatever
  `can_view_conversation` answers.
- A direct chat that lost one of its accounts (`Access.closed`) keeps its other person as
  a member for reading, read state, archive and preferences; nothing can be written in it
  (messages, replies, files, polls, votes, reactions) and no message can be edited
  (deleting one's own still works).
"""
from __future__ import annotations

from dataclasses import dataclass

from .models import Conversation, ConversationParticipant
from .policy import get_messaging_policy

MEMBER = "member"
GUEST = "guest"
READER = "reader"


class MessagingPermissionDenied(PermissionError):
    pass


class ConversationClosed(MessagingPermissionDenied):
    """Writing in the private chat of a deleted account: nobody can any more."""


def is_closed(conversation):
    """A private chat that lost one of its two accounts: read only for the other person."""
    return conversation.kind == Conversation.Kind.DIRECT and (conversation.user_low_id is None or conversation.user_high_id is None)


@dataclass(frozen=True)
class Access:
    """`level` is member, guest, reader or None (nothing). `participant` is the live
    participant row of the person, whatever the level; guests and readers have none.
    `closed` is the private chat of a deleted account: its remaining person keeps the
    level (history, read state, archive, preferences) but writes nothing."""
    level: str | None
    participant: ConversationParticipant | None = None
    closed: bool = False

    @property
    def can_read(self):
        return self.level is not None

    @property
    def can_participate(self):
        return self.level in (MEMBER, GUEST)

    @property
    def can_write(self):
        return self.can_participate and not self.closed

    @property
    def is_member(self):
        return self.participant is not None


def _policy(conversation):
    return get_messaging_policy(conversation.app.app_key)


def grants_guest_access(actor, conversation):
    """Whether the app lets `actor` read and write here without belonging. Never asked
    for a direct chat."""
    if conversation.kind == Conversation.Kind.DIRECT:
        return False
    check = getattr(_policy(conversation), "has_access_without_membership", None)
    return bool(check is not None and check(actor=actor, conversation=conversation))


def level_for(actor, conversation, *, has_live_row):
    """The access level of `actor`, given whether they hold a live participant row."""
    policy = _policy(conversation)
    if conversation.kind == Conversation.Kind.DIRECT:
        if actor.pk not in (conversation.user_low_id, conversation.user_high_id):
            return None
        if not policy.can_view_conversation(actor=actor, conversation=conversation):
            return None
        return MEMBER if has_live_row else READER
    if has_live_row:
        return MEMBER if policy.can_view_conversation(actor=actor, conversation=conversation) else None
    if grants_guest_access(actor, conversation):
        return GUEST
    return READER if policy.can_view_conversation(actor=actor, conversation=conversation) else None


def resolve(actor, conversation):
    participant = ConversationParticipant.objects.filter(conversation=conversation, user=actor, removed_at__isnull=True).first()
    return Access(level_for(actor, conversation, has_live_row=participant is not None), participant, is_closed(conversation))


def require_read(actor, conversation):
    access = resolve(actor, conversation)
    if not access.can_read:
        raise MessagingPermissionDenied("Conversation access is not permitted.")
    return access


def require_write(actor, conversation):
    access = resolve(actor, conversation)
    if not access.can_participate:
        raise MessagingPermissionDenied("Current user is not a conversation participant.")
    if access.closed:
        raise ConversationClosed("The other account of this conversation was deleted.")
    return access


def require_participant(actor, conversation):
    """Like `require_write`, but a chat of a deleted account still answers: read state is
    not writing."""
    access = resolve(actor, conversation)
    if not access.can_participate:
        raise MessagingPermissionDenied("Current user is not a conversation participant.")
    return access


def require_member(actor, conversation):
    access = resolve(actor, conversation)
    if access.level != MEMBER:
        raise MessagingPermissionDenied("Current user is not a conversation participant.")
    return access.participant


def readable_conversation_ids(actor, conversations):
    """The ids of the given conversations `actor` may read, with one query for the rows."""
    conversations = list(conversations)
    live = set(ConversationParticipant.objects.filter(
        user=actor, conversation__in=[c.pk for c in conversations], removed_at__isnull=True,
    ).values_list("conversation_id", flat=True))
    return {c.pk for c in conversations if level_for(actor, c, has_live_row=c.pk in live) is not None}


def member_readable_ids(actor, conversations):
    """The ids of the given conversations `actor` may read, for conversations in which
    they hold a live participant row (the list of their chats). The same answer as
    `level_for(..., has_live_row=True)` per chat, but an app that offers
    `viewable_conversation_ids(*, actor, conversations)` is asked once per app instead of
    once per chat. The direct-chat rule stays in the core: a person who is neither of the
    two people of a direct chat gets nothing, whatever the app answers; and the answer of
    the app can only narrow the chats it was given."""
    by_app = {}
    for conversation in conversations:
        if conversation.kind == Conversation.Kind.DIRECT and actor.pk not in (conversation.user_low_id, conversation.user_high_id):
            continue
        by_app.setdefault(conversation.app.app_key, []).append(conversation)
    allowed = set()
    for app_key, group in by_app.items():
        policy = get_messaging_policy(app_key)
        batch = getattr(policy, "viewable_conversation_ids", None)
        if batch is None:
            allowed.update(c.pk for c in group if policy.can_view_conversation(actor=actor, conversation=c))
        else:
            answered = {str(value) for value in batch(actor=actor, conversations=list(group))}
            allowed.update(c.pk for c in group if str(c.pk) in answered)
    return allowed


def live_people(conversation):
    return [row.user for row in ConversationParticipant.objects.select_related("user").filter(conversation=conversation, removed_at__isnull=True)]


def visible_people(actor, conversation):
    """The live participants `actor` may see, in display order. The app can only narrow
    the list: its answer is intersected with the live participants."""
    from .serializers import display_name

    people = live_people(conversation)
    narrow = getattr(_policy(conversation), "visible_participants", None)
    if narrow is not None:
        allowed = {user.pk for user in narrow(actor=actor, conversation=conversation, participants=list(people))}
        people = [user for user in people if user.pk in allowed]
    return sorted(people, key=lambda user: ((display_name(user) or "").casefold(), user.pk))
