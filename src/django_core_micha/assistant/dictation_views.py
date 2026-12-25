"""``POST /assistant/chats/{chat_id}/dictation/``: one recording in, the recognised text out.

Allowed for exactly the people who may send a message in the chat. The route creates no turn and changes nothing in
the chat. Whatever goes wrong inside is answered with a refusal code: no exception leaves this module, so no error
report can capture the recording or the text from a stack frame.
"""
import logging

from django.http import Http404
from rest_framework.exceptions import APIException, ParseError, Throttled, UnsupportedMediaType
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from django_core_micha.auth.throttles import DictationThrottle

from . import dictation, dictation_audio
from .dictation_errors import STATUS, DictationError

log = logging.getLogger(__name__)

_OVERHEAD_BYTES = 64 * 1024  # multipart framing around the recording


def _refusal(code):
    if code not in STATUS:  # a code the guard or a billing hook added since: answered, never an exception
        log.error("Dictation refused with an unknown code")
        code = "dictation_failed"
    response = Response({"code": code, "error": code}, status=STATUS[code])
    response["Cache-Control"] = "no-store"
    return response


def _recording(request):
    """The measured recording of the body's one ``audio`` file; every uploaded file is closed, refused or not."""
    data = request.data  # reads the body; a body that is not multipart is refused here
    try:
        # ``data`` lists text values and files together: exactly one value under ``audio``, and it is a file
        if set(data) != {"audio"} or len(data.getlist("audio")) != 1 or "audio" not in request.FILES:
            raise DictationError("unsupported_audio")
        upload = request.FILES["audio"]
        if upload.size > dictation_audio.MAX_BYTES:
            raise DictationError("audio_too_large")
        return dictation_audio.inspect_recording(upload.read())
    finally:
        for _, uploads in request.FILES.lists():
            for uploaded in uploads:
                uploaded.close()


class DictationView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser]

    def get_throttles(self):
        return [*super().get_throttles(), DictationThrottle()]

    def handle_exception(self, exc):
        response = super().handle_exception(exc)
        if isinstance(exc, Throttled):
            response.data = {"code": "throttled", "error": "throttled"}
        elif isinstance(exc, (ParseError, UnsupportedMediaType)):
            response.data = {"code": "unsupported_audio", "error": "unsupported_audio"}
            response.status_code = STATUS["unsupported_audio"]
        response["Cache-Control"] = "no-store"
        return response

    def post(self, request, chat_id):
        try:
            return self._dictate(request, chat_id)
        except (Http404, APIException):  # answered by ``handle_exception`` like on the other chat routes
            raise
        except DictationError as exc:
            return _refusal(exc.code)
        except Exception as exc:  # the type only: a message or a frame could hold the recording
            log.error("Dictation failed (%s)", type(exc).__name__)
            return _refusal("dictation_failed")

    def _dictate(self, request, chat_id):
        chat = dictation.usable_chat(request.user, chat_id)
        switch = dictation.require_available()
        try:
            declared = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            declared = 0
        if declared > dictation_audio.MAX_BYTES + _OVERHEAD_BYTES:
            raise DictationError("audio_too_large")  # refused before the body is read
        text = dictation.transcribe_for_chat(request.user, chat, switch, _recording(request))
        response = Response({"text": text})
        response["Cache-Control"] = "no-store"
        return response
