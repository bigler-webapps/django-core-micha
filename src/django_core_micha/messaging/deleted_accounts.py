"""What the messaging keeps when an account is deleted, whoever deletes it.

A private chat stays with the other person as the chat of a deleted account: the
deleted side of the chat becomes empty (`on_delete=SET_NULL`), the messages stay
without a sender, and nobody can write in the chat any more (`access.py`). When both
accounts of a private chat are gone the chat is deleted with its messages, and the
files attached to them are removed from storage after the commit.

The receivers run for every way an account is deleted: the person's own deletion, the
administration, a script. A chat is only ever deleted here once nobody is left in it.
"""
from __future__ import annotations

from django.db.models import Q

from .models import Conversation, MessageAttachment


def remember_direct_chats(sender, instance, **kwargs):
    """Before the account goes: note its private chats for the cleanup after it."""
    instance._dcm_direct_chat_ids = list(
        Conversation.objects.filter(Q(user_low=instance) | Q(user_high=instance), kind=Conversation.Kind.DIRECT)
        .values_list("pk", flat=True)
    )


def delete_chats_without_people(sender, instance, **kwargs):
    """After the account is gone: delete the private chats nobody is left in.

    Read after the deletion, so a second account deleted at the same time (or by a
    transaction that committed meanwhile) is seen: the last one to delete finds both
    sides empty.
    """
    ids = getattr(instance, "_dcm_direct_chat_ids", None)
    if not ids:
        return
    from .attachments import remove_files_of_rows

    empty = Conversation.objects.filter(
        pk__in=ids, kind=Conversation.Kind.DIRECT, user_low__isnull=True, user_high__isnull=True
    )
    # The rows go with the chat by cascade; their files in storage do not.
    remove_files_of_rows(MessageAttachment.objects.filter(message__conversation__in=empty))
    empty.delete()
