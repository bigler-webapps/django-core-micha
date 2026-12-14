"""Per-call trusted evidence for the Claude subscription route (``claude_cli``) under the modes contract.

Technical capability (``WorkloadMasking`` naming ``claude_cli``) is not a grant. Every chat turn and every
one-shot completion on this route needs current evidence from trusted app code that the caller is an
authenticated Operator who owns an eligible personal workspace. A role, superuser flag, browser parameter
or an installed CLI proves nothing. The evidence is re-read before each disclosure and must keep its revision.
"""
from dataclasses import dataclass

from asgiref.sync import sync_to_async
from django.conf import settings
from django.utils.module_loading import import_string

from .drivers.base import DriverError

DRIVER = "claude_cli"


@dataclass(frozen=True)
class SubscriptionEvidence:
    """What the app hook ``DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE(user, workload, chat)`` must return."""
    user_id: object
    workload: str
    revision: str
    operator: bool = False
    personal_workspace_owner_id: object = None
    chat_id: object = None


def applies(driver):
    """True when this driver is the subscription route under the modes contract."""
    from .masking_contract import MODES, masking_contract
    if driver != DRIVER:
        return False
    try:
        return masking_contract() == MODES
    except Exception:
        return True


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
            from .hooks import can_access_scope, is_shared_scope
            from .models import AssistantChat
            if (workload != "chat" or not isinstance(chat, AssistantChat) or not chat._state.adding
                    or chat.owner_id != user.pk or not can_access_scope(user, chat.scope)
                    or is_shared_scope(chat.scope)):
                _refuse()
        elif workload == "chat" and chat is not None:
            # Ownership and scope are read fresh on every check: a transfer or a shared scope ends the grant.
            from .models import AssistantChat
            chat = AssistantChat.objects.get(pk=chat.pk)
        hook = getattr(settings, "DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE", None)
        hook = import_string(hook) if isinstance(hook, str) else hook
        if not callable(hook):
            _refuse()
        evidence = hook(user, workload, chat)
        if (type(evidence) is not SubscriptionEvidence or evidence.workload != workload
                or evidence.operator is not True or evidence.user_id != user.pk
                or evidence.personal_workspace_owner_id != user.pk
                or not isinstance(evidence.revision, str) or not evidence.revision
                or len(evidence.revision) > 128):
            _refuse()
        if workload == "chat":
            from .hooks import is_shared_scope
            if (chat is None or evidence.chat_id != chat.pk or chat.owner_id != user.pk
                    or is_shared_scope(chat.scope)):
                _refuse()
        elif workload == "completion":
            if chat is not None or evidence.chat_id is not None:
                _refuse()
        else:
            _refuse()
        return evidence.revision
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
