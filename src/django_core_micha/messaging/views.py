"""Authenticated REST surface for the consumer-agnostic messaging domain."""
from __future__ import annotations

import uuid

from django.contrib.auth import get_user_model
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.http import FileResponse, Http404
from django.utils import timezone
from rest_framework import status
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated

from .models import (Conversation, ConversationParticipant, Message, MessagingScope,
                     MessageThreadReceipt, Poll, resolve_messaging_app, MessagingTenantResolutionError)
from . import access, announcement_mail
from .conversation_list import conversation_page, list_limit
from .history import build_page, decorate, page_limit, paginate_rows, requested_position
from .serializers import (MessageInputSerializer, PollInputSerializer, add_viewer_state,
                          serialize_conversation_detail, serialize_conversation_row, serialize_message,
                          serialize_person, serialize_poll)
from .access import ConversationClosed
from .services import (MessagingPermissionDenied, add_reaction, archive_conversation,
                       batch_read_status, close_poll, create_conversation, create_poll, edit_message, mark_read,
                       mark_thread_read, open_direct, read_status, remove_reaction,
                       send_message, set_preferences, unread_counts, update_conversation_config,
                       vote_poll)
from .models import MessageAttachment


class ConversationClosedDenied(PermissionDenied):
    """403 with a code of its own: the other account of this private chat was deleted."""
    default_code = "conversation_closed"

    def __init__(self):
        super().__init__(detail={"code": "Messaging.ACCOUNT_DELETED"})


def _poll_response(poll, user):
    poll = Poll.objects.select_related("message__conversation__app").prefetch_related("options__votes").get(pk=poll.pk)
    result = serialize_poll(poll)
    result["voted_option_ids"] = [str(option_id) for option_id in poll.options.filter(votes__user=user).values_list("id", flat=True)]
    return result


def _thread_receipt(message, user):
    """thread_last_read_at is viewer-specific and REST-only — never part of
    serialize_message's own output, or it would leak into the message/message_edited
    realtime frames the same way voted_option_ids must never leak into poll_updated."""
    return MessageThreadReceipt.objects.filter(root=message, user=user).values_list("last_read_at", flat=True).first()


def _message_response(message, user):
    data = add_viewer_state(serialize_message(message), message, user)
    data["thread_last_read_at"] = _thread_receipt(message, user)
    return data


def _serialize_rows(rows, user):
    """Viewer-specific projection of a page: thread_last_read_at is attached via exactly
    one bulk query for the whole page (not per row) — the N+1 case this WO guards
    against; own reactions and votes come from the prefetched rows."""
    receipts = dict(MessageThreadReceipt.objects.filter(user=user, root_id__in=[row.id for row in rows]).values_list("root_id", "last_read_at"))
    results = []
    for row in rows:
        data = add_viewer_state(serialize_message(row), row, user)
        data["thread_last_read_at"] = receipts.get(row.id)
        results.append(data)
    return results


def _message_page_response(request, queryset, user):
    """Forward cursor-paginated message list, oldest first."""
    rows, next_cursor = paginate_rows(request, queryset)
    return Response({"results": _serialize_rows(rows, user), "next_cursor": next_cursor})


def _idempotency_request_id(request, values):
    """Make the HTTP retry key and optimistic client ID one stable identity."""
    header = request.headers.get("Idempotency-Key")
    supplied = values.get("client_request_id")
    # `supplied` is already a `uuid.UUID` when it comes from a serializer's `UUIDField`
    # (send-message, create-poll); the attachment upload path passes it straight from
    # raw multipart body data as a `str`. Coerce unconditionally, independent of whether
    # a header is present -- a malformed value must be a clear 400 here, not reach
    # `send_message`/`Message.objects.filter(client_request_id=...)` as a raw string and
    # 500 on Django's own uncaught `UUIDField` `ValidationError` (no header case), and
    # not compare `str != UUID` unnormalized, which is always True in Python and
    # rejected every attachment upload unconditionally (header case).
    if supplied and not isinstance(supplied, uuid.UUID):
        try:
            supplied = uuid.UUID(str(supplied))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValidationError({"client_request_id": "Must be a UUID."}) from exc
        values["client_request_id"] = supplied
    if header:
        try:
            header_id = uuid.UUID(header)
        except (ValueError, TypeError) as exc:
            raise ValidationError({"Idempotency-Key": "Must be a UUID."}) from exc
        if supplied and supplied != header_id:
            raise ValidationError({"client_request_id": "Must match Idempotency-Key."})
        values["client_request_id"] = header_id
    return values


class MessagingView(APIView):
    permission_classes = [IsAuthenticated]
    def _access_conversation(self, request, conversation_id):
        conversation = get_object_or_404(Conversation.objects.select_related("app", "scope", "user_low", "user_high"), pk=conversation_id)
        return conversation, access.resolve(request.user, conversation)

    def _viewer_conversation(self, request, conversation_id):
        """Whoever may read the chat: member, guest or reader."""
        conversation, found = self._access_conversation(request, conversation_id)
        # A denied view is deliberately indistinguishable from a missing object.
        if not found.can_read:
            raise NotFound()
        return conversation

    def _writer_conversation(self, request, conversation_id):
        """Whoever may write in the chat: member or guest (not a mere reader)."""
        conversation, found = self._access_conversation(request, conversation_id)
        if not found.can_write:
            if found.can_participate and found.closed:
                raise ConversationClosedDenied()
            raise NotFound()
        return conversation

    def _participant_reader_conversation(self, request, conversation_id):
        """Member or guest, also in the chat of a deleted account: for read state, which
        is not writing."""
        conversation, found = self._access_conversation(request, conversation_id)
        if not found.can_participate:
            raise NotFound()
        return conversation

    def _participant_conversation(self, request, conversation_id):
        """Members only, for what a guest has no row for (archive, preferences)."""
        conversation, found = self._access_conversation(request, conversation_id)
        if found.level != access.MEMBER:
            raise NotFound()
        return conversation

    @staticmethod
    def _service(call):
        try:
            return call()
        except ConversationClosed as exc:
            raise ConversationClosedDenied() from exc
        except MessagingPermissionDenied as exc:
            raise PermissionDenied() from exc
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)}) from exc


class ConversationListView(MessagingView):
    def get(self, request):
        participant_filters = {"participants__user": request.user, "participants__removed_at__isnull": True}
        if request.query_params.get("include_archived") != "true":
            participant_filters["participants__archived_at__isnull"] = True
        qs = Conversation.objects.select_related("app", "scope", "user_low", "user_high").filter(**participant_filters)
        for field in ("scope_kind", "content_type", "object_id"):
            if request.query_params.get(field):
                qs = qs.filter(**{f"scope__{field.replace('scope_', '')}": request.query_params[field]})
        # Every row has a live participant row of this person: the member rule applies.
        # The order of chats differs from the chronological message cursor.
        rows, participants, next_cursor = conversation_page(request.user, qs, limit=list_limit(request), cursor=request.query_params.get("cursor"))
        return Response({"results": [serialize_conversation_row(c, participants[c.pk]) for c in rows], "next_cursor": next_cursor})


class DirectConversationView(MessagingView):
    def post(self, request):
        target = get_object_or_404(get_user_model(), pk=request.data.get("target_user_id"))
        scope_id = request.data.get("scope")
        scope = get_object_or_404(MessagingScope.objects.select_related("app"), pk=scope_id) if scope_id else None
        try:
            app = resolve_messaging_app(scope=scope)
        except MessagingTenantResolutionError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        # Core resolves the tenant above; the app policy decides whether this
        # target may be addressed in it before open_direct creates any rows.
        conversation = self._service(lambda: open_direct(actor=request.user, target=target, app=app, scope=scope))
        return Response(serialize_conversation_detail(conversation, request.user, access.resolve(request.user, conversation)), status=status.HTTP_201_CREATED)


class ConversationCreateView(MessagingView):
    kind = None
    def post(self, request):
        scope = get_object_or_404(MessagingScope.objects.select_related("app"), pk=request.data.get("scope"))
        participant_ids = request.data.get("participant_ids", [])
        if not isinstance(participant_ids, list): raise ValidationError({"participant_ids": "Must be a list."})
        users = list(get_user_model().objects.filter(pk__in=participant_ids))
        conversation = self._service(lambda: create_conversation(actor=request.user, app=scope.app, scope=scope, kind=self.kind, title=request.data.get("title"), participant_users=users, external_key=request.data.get("external_key")))
        return Response(serialize_conversation_detail(conversation, request.user, access.resolve(request.user, conversation)), status=status.HTTP_201_CREATED)


class ConversationDetailView(MessagingView):
    def get(self, request, conversation_id):
        conversation, found = self._access_conversation(request, conversation_id)
        if not found.can_read:
            raise NotFound()
        return Response(serialize_conversation_detail(conversation, request.user, found))


class AnnouncementMailView(MessagingView):
    """What the author is offered before sending an announcement: whether mail is
    offered, what is chosen at first, and to how many people it would go."""
    def get(self, request, conversation_id):
        conversation, found = self._access_conversation(request, conversation_id)
        if not found.can_read:
            raise NotFound()
        if not announcement_mail.can_announce(request.user, conversation, found):
            raise PermissionDenied()
        offer = announcement_mail.offer(request.user, conversation)
        if offer is None:
            return Response({"offered": False, "default": False, "recipient_count": 0})
        count = len(announcement_mail.mail_recipients(conversation, author=request.user, level=offer.level))
        return Response({"offered": True, "default": bool(offer.default), "recipient_count": count})


class ConversationParticipantsView(MessagingView):
    def get(self, request, conversation_id):
        conversation = self._viewer_conversation(request, conversation_id)
        return Response({"results": [serialize_person(user) for user in access.visible_people(request.user, conversation)]})


class ConversationMessagesView(MessagingView):
    def get(self, request, conversation_id):
        conversation = self._viewer_conversation(request, conversation_id)
        include_replies = request.query_params.get("include_replies") == "true"
        all_messages = Message.objects.filter(conversation=conversation)
        mode, value = requested_position(request)
        if mode is None:
            visible = all_messages if include_replies else all_messages.filter(reply_to__isnull=True)
            return _message_page_response(request, decorate(visible), request.user)
        page = build_page(mode, value, all_messages=all_messages, include_replies=include_replies, limit=page_limit(request))
        return Response({"results": _serialize_rows(page["rows"], request.user), "older_cursor": page["older_cursor"],
                         "newer_cursor": page["newer_cursor"], "has_older": page["has_older"], "has_newer": page["has_newer"]})
    def post(self, request, conversation_id):
        conversation = self._viewer_conversation(request, conversation_id); data = MessageInputSerializer(data=request.data); data.is_valid(raise_exception=True)
        values = _idempotency_request_id(request, data.validated_data)
        reply = get_object_or_404(Message, pk=values.pop("reply_to")) if values.get("reply_to") else None
        message, created = self._service(lambda: send_message(actor=request.user, conversation=conversation, reply_to=reply, **values))
        return Response(_message_response(message, request.user), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class ConversationAttachmentView(MessagingView):
    def post(self, request, conversation_id):
        conversation = self._viewer_conversation(request, conversation_id)
        files = request.FILES.getlist("files[]") or request.FILES.getlist("files")
        if not files: raise ValidationError({"files": "At least one file is required."})
        values = _idempotency_request_id(request, {"client_request_id": request.data.get("client_request_id")})
        reply = get_object_or_404(Message, pk=request.data["reply_to"]) if request.data.get("reply_to") else None
        # Keep message, files, notification and realtime callbacks in one outer
        # transaction; callbacks registered by send_message run only after every
        # attachment is durable, and are discarded on validation/scan failure.
        with transaction.atomic():
            message, created = self._service(lambda: send_message(actor=request.user, conversation=conversation, body=request.data.get("body"), reply_to=reply, client_request_id=values.get("client_request_id")))
            if created:
                from .attachments import create_attachment
                created_attachments = []
                try:
                    for order, upload in enumerate(files):
                        created_attachments.append(create_attachment(message=message, upload=upload, order=order))
                except Exception as exc:
                    from django.core.files.storage import default_storage
                    from .crypto import decrypt_text
                    for attachment in created_attachments:
                        for key in (attachment.blob_key, attachment.thumbnail_key):
                            if key:
                                default_storage.delete(decrypt_text(app_key=conversation.app.app_key, value=key))
                    # attachments.py raises django.core.exceptions.ValidationError for every
                    # rejection (bad MIME, oversize, mismatch, scan-hook denial). DRF's
                    # exception handler only special-cases Http404 and
                    # django.core.exceptions.PermissionDenied — an uncaught Django
                    # ValidationError propagates as an unhandled 500, not a 400. Translate
                    # it explicitly; anything else is a real bug and re-raises as-is.
                    if isinstance(exc, DjangoValidationError):
                        raise ValidationError({"files": exc.messages}) from exc
                    raise
        message = decorate(Message.objects.filter(pk=message.pk)).get()
        return Response(_message_response(message, request.user), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class AttachmentDownloadView(MessagingView):
    thumbnail = False
    def get(self, request, attachment_id):
        thumbnail = self.thumbnail
        attachment = get_object_or_404(MessageAttachment.objects.select_related("message__conversation__app"), pk=attachment_id)
        self._viewer_conversation(request, attachment.message.conversation_id)
        if attachment.message.deleted_at is not None:
            raise Http404
        from .attachments import attachment_bytes
        try: data = attachment_bytes(attachment, thumbnail=thumbnail)
        except FileNotFoundError: raise Http404
        response = FileResponse(__import__("io").BytesIO(data), as_attachment=True, filename="thumbnail.png" if thumbnail else "attachment")
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Type"] = "image/png" if thumbnail else attachment.content_type
        return response


class MessageDetailView(MessagingView):
    def _message(self, request, message_id):
        message = get_object_or_404(decorate(Message.objects.all()), pk=message_id)
        self._viewer_conversation(request, message.conversation_id); return message
    def get(self, request, message_id): return Response(_message_response(self._message(request, message_id), request.user))
    def patch(self, request, message_id):
        message = self._message(request, message_id)
        updated = self._service(lambda: edit_message(actor=request.user, message=message, body=request.data.get("body", message.body), title=request.data.get("title", message.title), link_target=request.data.get("link_target", message.link_target)))
        return Response(_message_response(updated, request.user))
    def delete(self, request, message_id):
        from .services import soft_delete_message
        self._service(lambda: soft_delete_message(actor=request.user, message=self._message(request, message_id)))
        return Response(status=status.HTTP_204_NO_CONTENT)


class ReactionView(MessagingView):
    def post(self, request, message_id):
        message = get_object_or_404(Message, pk=message_id); self._writer_conversation(request, message.conversation_id)
        self._service(lambda: add_reaction(actor=request.user, message=message, emoji=request.data.get("emoji")))
        refreshed = decorate(Message.objects.filter(pk=message.pk)).get()
        return Response(_message_response(refreshed, request.user))
    def delete(self, request, message_id, emoji):
        message = get_object_or_404(Message, pk=message_id); self._writer_conversation(request, message.conversation_id)
        self._service(lambda: remove_reaction(actor=request.user, message=message, emoji=emoji)); return Response(status=status.HTTP_204_NO_CONTENT)


class ConversationReadView(MessagingView):
    def post(self, request, conversation_id):
        conversation = self._participant_reader_conversation(request, conversation_id); self._service(lambda: mark_read(actor=request.user, conversation=conversation)); return Response(status=status.HTTP_204_NO_CONTENT)


class ReadStatusView(MessagingView):
    def get(self, request, message_id):
        message = get_object_or_404(Message.objects.select_related("conversation__app"), pk=message_id); self._viewer_conversation(request, message.conversation_id)
        return Response(self._service(lambda: read_status(actor=request.user, message=message)))


class BatchReadStatusView(MessagingView):
    MAX_IDS = 100

    def post(self, request):
        message_ids = request.data.get("message_ids")
        if not isinstance(message_ids, list) or not message_ids:
            raise ValidationError({"message_ids": "Must be a non-empty list."})
        if len(message_ids) > self.MAX_IDS:
            raise ValidationError({"message_ids": f"Must not exceed {self.MAX_IDS} ids."})
        # Every other message-id input in this module arrives through a `<uuid:...>` URL
        # converter, which 404s cleanly on a malformed value before the view ever runs.
        # This endpoint takes ids from the POST body instead, so the same shape check must
        # happen explicitly -- an unvalidated id reaching `Message.objects.filter(pk__in=...)`
        # raises Django's `core.exceptions.ValidationError` (a different class from the
        # `ValueError` `_service` catches), which is unhandled and 500s.
        try:
            message_ids = [str(uuid.UUID(str(value))) for value in message_ids]
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValidationError({"message_ids": "Every id must be a valid UUID."}) from exc
        return Response(self._service(lambda: batch_read_status(actor=request.user, message_ids=message_ids)))


class ConversationArchiveView(MessagingView):
    def post(self, request, conversation_id):
        conversation = self._participant_conversation(request, conversation_id); self._service(lambda: archive_conversation(actor=request.user, conversation=conversation, archived=bool(request.data.get("archived", True)))); return Response(status=status.HTTP_204_NO_CONTENT)


class ConversationPreferencesView(MessagingView):
    def post(self, request, conversation_id):
        conversation = self._participant_conversation(request, conversation_id); participant = self._service(lambda: set_preferences(actor=request.user, conversation=conversation, **{key: request.data[key] for key in ("muted", "email_enabled", "push_enabled") if key in request.data}))
        return Response({"muted": participant.muted, "email_enabled": participant.email_enabled, "push_enabled": participant.push_enabled})


class ConversationPollView(MessagingView):
    def post(self, request, conversation_id):
        conversation = self._viewer_conversation(request, conversation_id)
        data = PollInputSerializer(data=request.data); data.is_valid(raise_exception=True)
        values = _idempotency_request_id(request, data.validated_data)
        poll, created = self._service(lambda: create_poll(actor=request.user, conversation=conversation, question=values["question"], options=values["options"], allow_multiple=values.get("allow_multiple", False), client_request_id=values.get("client_request_id")))
        return Response(_poll_response(poll, request.user), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class PollVoteView(MessagingView):
    def post(self, request, poll_id):
        poll = get_object_or_404(Poll.objects.select_related("message__conversation__app"), pk=poll_id)
        self._writer_conversation(request, poll.message.conversation_id)
        poll = self._service(lambda: vote_poll(actor=request.user, poll=poll, option_ids=request.data.get("option_ids") or []))
        return Response(_poll_response(poll, request.user))


class PollCloseView(MessagingView):
    def post(self, request, poll_id):
        poll = get_object_or_404(Poll.objects.select_related("message__conversation__app"), pk=poll_id)
        self._writer_conversation(request, poll.message.conversation_id)
        poll = self._service(lambda: close_poll(actor=request.user, poll=poll))
        return Response(_poll_response(poll, request.user))


class ThreadView(MessagingView):
    def get(self, request, root_id):
        root = get_object_or_404(Message.objects.select_related("conversation__app"), pk=root_id, reply_to__isnull=True)
        self._viewer_conversation(request, root.conversation_id)
        return _message_page_response(request, decorate(Message.objects.filter(reply_to=root)), request.user)


class ThreadReadView(MessagingView):
    def post(self, request, root_id):
        root = get_object_or_404(Message, pk=root_id, reply_to__isnull=True)
        self._participant_reader_conversation(request, root.conversation_id)
        receipt = self._service(lambda: mark_thread_read(actor=request.user, root=root))
        # A guest has no read state: the call succeeds and answers nothing stored.
        return Response({"last_read_at": receipt.last_read_at if receipt is not None else None})


class ConversationConfigView(MessagingView):
    def get(self, request, conversation_id):
        return Response(self._viewer_conversation(request, conversation_id).scope.config)

    def patch(self, request, conversation_id):
        conversation = self._viewer_conversation(request, conversation_id)
        scope = self._service(lambda: update_conversation_config(actor=request.user, conversation=conversation, config=request.data.get("config", request.data)))
        return Response(scope.config)


class UnreadCountView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request):
        return Response(unread_counts(
            actor=request.user,
            exclude_muted=request.query_params.get("exclude_muted") == "true",
            exclude_archived=request.query_params.get("exclude_archived") == "true"))
