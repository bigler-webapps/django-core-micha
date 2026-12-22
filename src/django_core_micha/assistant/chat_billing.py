"""Which project's team pool may pay a chat's model calls, and whether a turn fell back to the user's own tokens."""
import logging

from django_core_micha.ai_policy.ai_guard import CHAT_TURN_PREFIX
from django_core_micha.ai_policy.models import AIGuardReservation

from .drivers.base import DriverError
from .hooks import _hook

log = logging.getLogger(__name__)


def billing_project(user, chat):
    """The app's project reference of a chat, or ``None``; a broken hook refuses the call.

    The reference comes from ``DCM_ASSISTANT_BILLING_PROJECT`` only, never from the client. A hook that fails must
    not let the user's own tokens pay instead, so it ends the call with ``accounting_unavailable``.
    """
    try:
        hook = _hook("BILLING_PROJECT")
        project = hook(user, chat) if hook else None
        if project is not None and not isinstance(project, str):
            raise TypeError("billing_project_must_be_a_string_or_none")
    except Exception as exc:
        log.error("Assistant billing project hook failed (%s)", type(exc).__name__)
        raise DriverError("accounting_unavailable") from None
    return project


def turn_fell_back(turn_id):
    """Whether own tokens paid a request of the turn because the team pool could not cover it."""
    return AIGuardReservation.objects.filter(
        reference__startswith=f"{CHAT_TURN_PREFIX}{turn_id}:", pool_fallback=True).exclude(status="released").exists()
