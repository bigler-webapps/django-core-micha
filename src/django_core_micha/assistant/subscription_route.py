"""The Claude subscription route (``claude_cli``): who may use it, and its per-call evidence.

The route is open exactly to superusers (billing group ``operator``) while the global ``operator_subscription``
switch of the configuration state is on; ``route_open`` is that one rule, and it decides on the user's current
database row, never on a user object that has been held for a while (an open WebSocket keeps its user for the
life of the connection). Every chat turn and every one-shot completion on this route additionally needs fresh
evidence at each disclosure: the user is re-read from the database and the rule is evaluated again, so a
deactivation, a lost superuser flag or a switched-off route ends the call. The evidence "revision" is a
constant: it can only be present or absent.
"""
from asgiref.sync import sync_to_async

from django_core_micha.ai_policy import app_config
from django_core_micha.ai_policy.groups import group_for

from .drivers.base import DriverError

DRIVER = "claude_cli"
REVISION = "operator-subscription"


def _current_user(user):
    """The user's current database row; the object itself when it is not a stored account. None: the account is gone."""
    manager = getattr(type(user), "_default_manager", None)
    pk = getattr(user, "pk", None)
    if manager is None or pk is None:
        return user
    return manager.filter(pk=pk).first()


def route_open(user):
    """True when the subscription route is open to this user right now (decided on the stored account)."""
    current = _current_user(user)
    return current is not None and group_for(current) == "operator" and app_config.operator_subscription()


def _refuse():
    raise DriverError("protected_content_unavailable") from None


def check_subscription_evidence(user, workload, chat=None, *, precreation=False):
    """Return the evidence revision or raise DriverError without detail."""
    try:
        # Only a real account counts (an arbitrary object with the right attributes proves nothing), and its
        # state is read fresh: a deactivation during a call ends the grant.
        from django.contrib.auth import get_user_model
        if (not isinstance(user, get_user_model()) or user.pk is None or user.is_authenticated is not True):
            _refuse()
        user = type(user)._default_manager.get(pk=user.pk)
        if user.is_active is not True:
            _refuse()
        if precreation:
            from .hooks import can_access_scope
            from .models import AssistantChat
            if (workload != "chat" or not isinstance(chat, AssistantChat) or not chat._state.adding
                    or chat.owner_id != user.pk or not can_access_scope(user, chat.scope)):
                _refuse()
        elif workload == "chat" and chat is not None:
            # Ownership is read fresh on every check: a transfer ends the grant.
            from .models import AssistantChat
            chat = AssistantChat.objects.get(pk=chat.pk)
        if not route_open(user):
            _refuse()
        if workload == "chat":
            if chat is None or chat.owner_id != user.pk:
                _refuse()
        elif workload == "completion":
            if chat is not None:
                _refuse()
        else:
            _refuse()
        return REVISION
    except DriverError:
        raise
    except Exception:
        raise DriverError("protected_content_unavailable") from None


class SubscriptionGuard:
    """Evidence bound to one call: every recheck must still hold and keep the same revision."""

    def __init__(self, user, workload, chat, revision):
        self.user, self.workload, self.chat, self.revision = user, workload, chat, revision

    async def recheck(self):
        current = await sync_to_async(check_subscription_evidence)(self.user, self.workload, self.chat)
        if current != self.revision:
            raise DriverError("protected_content_unavailable")

    async def ok(self):
        try:
            await self.recheck()
            return True
        except DriverError:
            return False


async def open_guard(user, workload, chat=None):
    revision = await sync_to_async(check_subscription_evidence)(user, workload, chat)
    return SubscriptionGuard(user, workload, chat, revision)
