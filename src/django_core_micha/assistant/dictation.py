"""One dictation: admit it through ``ai_guard``, make the one provider call, settle or release the hold.

The project of the chat pays, as for every model call of the chat. The hold is for the measured length on the route
``elevenlabs`` with the purpose ``dictation``. It is settled once when anything reached the provider (as an estimate
when the outcome is unknown) and released when nothing did. Nothing of the recording or the text is stored or logged.
"""
import logging
import uuid

from django.http import Http404

from django_core_micha.ai_policy import ai_guard

from . import dictation_provider
from .access import can_view_chat
from .chat_billing import billing_project
from .dictation_errors import DictationError
from .dictation_setting import ROUTE, api_key, configured, is_available
from .drivers.base import DriverError
from .models import AssistantChat

log = logging.getLogger(__name__)

PURPOSE = "dictation"


def usable_chat(user, chat_id):
    """The chat the person may send a message in right now; ``Http404`` as on the other chat routes, else ``archived``.

    Read fresh and without ``reconcile_interrupted``: dictation does not change the chat.
    """
    chat = AssistantChat.objects.filter(pk=chat_id).first()
    if chat is None or not can_view_chat(user, chat):
        raise Http404
    if chat.archived_at:
        raise DictationError("archived")
    return chat


def _gone(user):
    """Whether the account was deleted while the call ran: nothing is left to charge or free."""
    gone = ai_guard.account_gone(getattr(user, "pk", None))
    if gone:
        log.info("Dictation ended after its account was deleted; nothing is charged")
    return gone


def _release(user, reference, reason):
    try:
        ai_guard.release(reference, reason=reason)
    except Exception as exc:
        if not _gone(user):
            log.error("Dictation hold could not be released (%s)", type(exc).__name__)


def _settle(user, reference, seconds, *, estimated):
    try:
        ai_guard.settle(reference, audio_seconds=seconds, usage_estimated=estimated)
    except Exception as exc:
        if _gone(user):
            return
        log.error("Dictation could not be settled (%s)", type(exc).__name__)
        raise DictationError("accounting_unavailable") from None


def require_available():
    """The app's switch while dictation is on offer, else ``dictation_unavailable``."""
    switch = configured()
    if switch is None or not is_available(switch):
        raise DictationError("dictation_unavailable")
    return switch


def transcribe_for_chat(user, chat, switch, recording):
    """The text of a measured recording. Raises ``DictationError``, ``Http404`` (access lost) or nothing else."""
    try:
        project = billing_project(user, chat)
    except DriverError as exc:
        raise DictationError(exc.code) from None
    reference = f"{PURPOSE}:{uuid.uuid4()}"
    try:
        ai_guard.reserve(user, reference=reference, purpose=PURPOSE, model=ROUTE,
                         max_audio_seconds=recording.seconds, team=project)
    except ai_guard.AIUsageDenied as exc:
        raise DictationError(exc.code) from None
    try:
        usable_chat(user, chat.pk)  # the last look before the call: access may have been withdrawn meanwhile
    except (Http404, DictationError):
        _release(user, reference, "access_lost")
        raise
    except BaseException:
        _release(user, reference, "access_check_failed")
        raise
    try:
        text = dictation_provider.transcribe(recording, api_key=api_key(switch), model=switch.model)
    except dictation_provider.NotReached as exc:
        _release(user, reference, exc.reason)
        raise DictationError(exc.code) from None
    except dictation_provider.Reached as exc:
        _settle(user, reference, recording.seconds, estimated=True)
        raise DictationError(exc.code) from None
    except Exception:  # only the preparation before any connection can fail otherwise: nothing was sent
        _release(user, reference, "call_not_made")
        raise
    _settle(user, reference, recording.seconds, estimated=False)
    if not text:
        raise DictationError("no_speech")
    return text
