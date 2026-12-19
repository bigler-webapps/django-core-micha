from io import BytesIO

import pytest
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.messaging.attachments import create_attachment
from django_core_micha.messaging.crypto import decrypt_text, register_messaging_app
from django_core_micha.messaging.models import (Conversation, ConversationParticipant, Message, MessageAttachment,
                                                MessagingApp, MessagingScope)
from django_core_micha.messaging.policy import MembershipSnapshot, register_messaging_policy, unregister_messaging_policy
from django_core_micha.messaging.serializers import serialize_message
from django_core_micha.messaging.services import soft_delete_message
from django_core_micha.messaging.views import AttachmentDownloadView


class Policy:
    def can_open_direct(self, **kwargs): return True
    def can_view_conversation(self, **kwargs): return True
    def can_post(self, **kwargs): return True
    def moderation_rights(self, **kwargs): return frozenset()
    def resolve_recipients(self, **kwargs): return []
    def provision_membership(self, **kwargs): return MembershipSnapshot([])
    def validate_scope(self, **kwargs): return {}


class Rollback(Exception):
    pass


@pytest.fixture
def message_with_image(db, tmp_path):
    key = Fernet.generate_key().decode()
    with override_settings(MESSAGING_KEYRINGS={"deletion-app": [key]}, MEDIA_ROOT=tmp_path):
        register_messaging_app("deletion-app")
        app = MessagingApp.objects.create(app_key="deletion-app", keyset_id="test")
        scope = MessagingScope.objects.create(app=app, kind="global")
        user = get_user_model().objects.create_user(username="deletion-user")
        conversation = Conversation.objects.create(app=app, scope=scope, kind="group")
        ConversationParticipant.objects.create(conversation=conversation, user=user)
        register_messaging_policy(app.app_key, Policy())
        message = Message.objects.create(conversation=conversation, sender=user, body="with image")
        from PIL import Image
        raw = BytesIO()
        Image.new("RGB", (8, 6), "red").save(raw, format="PNG")
        upload = SimpleUploadedFile("pic.png", raw.getvalue(), content_type="image/png")
        attachment = create_attachment(message=message, upload=upload, order=0)
        yield message, attachment, user
    unregister_messaging_policy("deletion-app")


def _blob_names(attachment):
    return [decrypt_text(app_key="deletion-app", value=key) for key in (attachment.blob_key, attachment.thumbnail_key)]


def test_soft_delete_removes_attachment_rows_and_blobs(message_with_image, django_capture_on_commit_callbacks):
    message, attachment, user = message_with_image
    names = _blob_names(attachment)
    assert len(names) == 2 and all(default_storage.exists(name) for name in names)

    with django_capture_on_commit_callbacks(execute=True):
        soft_delete_message(actor=user, message=message)

    assert not MessageAttachment.objects.filter(message=message).exists()
    assert not any(default_storage.exists(name) for name in names)


def test_soft_delete_removes_an_attachment_without_thumbnail(message_with_image, django_capture_on_commit_callbacks):
    message, image, user = message_with_image
    MessageAttachment.objects.filter(pk=image.pk).delete()
    upload = SimpleUploadedFile("doc.pdf", b"%PDF-1.4\n", content_type="application/pdf")
    attachment = create_attachment(message=message, upload=upload, order=0)
    assert not attachment.thumbnail_key
    blob_name = decrypt_text(app_key="deletion-app", value=attachment.blob_key)
    assert default_storage.exists(blob_name)

    with django_capture_on_commit_callbacks(execute=True):
        soft_delete_message(actor=user, message=message)

    assert not MessageAttachment.objects.filter(message=message).exists()
    assert not default_storage.exists(blob_name)


def test_failing_blob_delete_does_not_stop_the_others_or_leak_the_name(
    message_with_image, django_capture_on_commit_callbacks, monkeypatch, caplog
):
    message, attachment, user = message_with_image
    blob_name, thumbnail_name = _blob_names(attachment)
    real_storage = default_storage

    class FlakyStorage:
        def delete(self, name):
            if name == blob_name:
                raise OSError(f"storage unavailable for {name}")
            real_storage.delete(name)

    monkeypatch.setattr("django_core_micha.messaging.attachments.default_storage", FlakyStorage())

    with caplog.at_level("ERROR"):
        with django_capture_on_commit_callbacks(execute=True):
            soft_delete_message(actor=user, message=message)

    assert not MessageAttachment.objects.filter(message=message).exists()
    assert not default_storage.exists(thumbnail_name)
    assert default_storage.exists(blob_name)
    assert [r for r in caplog.records if r.levelname == "ERROR"]
    assert blob_name not in caplog.text
    assert thumbnail_name not in caplog.text


def test_blobs_survive_when_the_transaction_rolls_back(message_with_image, django_capture_on_commit_callbacks):
    message, attachment, user = message_with_image
    names = _blob_names(attachment)

    with django_capture_on_commit_callbacks(execute=True):
        with pytest.raises(Rollback):
            with transaction.atomic():
                soft_delete_message(actor=user, message=message)
                raise Rollback

    assert MessageAttachment.objects.filter(pk=attachment.pk).exists()
    assert all(default_storage.exists(name) for name in names)


def test_serializer_returns_no_attachments_for_a_deleted_message(message_with_image):
    message, attachment, _ = message_with_image
    assert len(serialize_message(Message.objects.get(pk=message.pk))["attachments"]) == 1

    Message.objects.filter(pk=message.pk).update(deleted_at="2026-01-01T00:00:00Z")

    assert serialize_message(Message.objects.get(pk=message.pk))["attachments"] == []


@pytest.mark.parametrize("path_suffix", ["", "thumbnail/"])
def test_download_of_a_deleted_message_attachment_is_404(message_with_image, path_suffix):
    message, attachment, user = message_with_image
    view = AttachmentDownloadView.as_view(thumbnail=bool(path_suffix))

    request = APIRequestFactory().get(f"/attachments/{attachment.id}/{path_suffix}"); force_authenticate(request, user=user)
    assert view(request, attachment_id=attachment.id).status_code == 200

    Message.objects.filter(pk=message.pk).update(deleted_at="2026-01-01T00:00:00Z")

    request = APIRequestFactory().get(f"/attachments/{attachment.id}/{path_suffix}"); force_authenticate(request, user=user)
    assert view(request, attachment_id=attachment.id).status_code == 404
