"""The files of a private chat go with the deletion of the last account in it, whatever the
app's own callbacks do at the commit."""
from io import BytesIO

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import Client
from PIL import Image

from django_core_micha.messaging.attachments import (create_attachment, delete_message_attachments,
                                                    remove_files_of_rows)
from django_core_micha.messaging.crypto import decrypt_text, register_messaging_app
from django_core_micha.messaging.models import (Conversation, Message, MessageAttachment, MessagingApp,
                                                MessagingScope)
from django_core_micha.messaging.policy import MembershipSnapshot, register_messaging_policy, unregister_messaging_policy
from django_core_micha.messaging.services import open_direct, send_message
from tests.test_account_self_deletion import INFO, PASSWORD, Policy, mailed_code, person, send, sign_in

pytestmark = pytest.mark.django_db(transaction=True)

User = get_user_model()


class ChatPolicy:
    def can_open_direct(self, **kwargs): return True
    def can_view_conversation(self, **kwargs): return True
    def can_post(self, **kwargs): return True
    def moderation_rights(self, **kwargs): return frozenset()
    def resolve_recipients(self, **kwargs): return []
    def provision_membership(self, **kwargs): return MembershipSnapshot([])
    def validate_scope(self, **kwargs): return {}


@pytest.fixture(autouse=True)
def app(social_api, monkeypatch):
    social_api.ACCOUNT_DELETION_ENABLED = True
    social_api.ACCOUNT_DELETION_POLICY = "tests.test_account_self_deletion.Policy"
    social_api.ENV_TYPE = "production"
    social_api.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    mail.outbox = []
    for name, value in {"script": None, "broken": False, "impersonating": False, "own_data_error": None, "own_data_calls": []}.items():
        monkeypatch.setattr(Policy, name, value)


def test_a_failing_callback_of_the_app_does_not_keep_the_files_of_a_chat_nobody_is_left_in(settings, monkeypatch, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    ada, bea = person(), person("bea@example.test", "Bea", "Bravo")
    register_messaging_app("test-app")
    app = MessagingApp.objects.create(app_key="test-app", keyset_id="test")
    scope = MessagingScope.objects.create(app=app, kind="global")
    register_messaging_policy(app.app_key, ChatPolicy())
    try:
        chat = open_direct(actor=ada, target=bea, app=app, scope=scope)
        message, _ = send_message(actor=ada, conversation=chat, body="a picture")
        raw = BytesIO()
        Image.new("RGB", (8, 6), "red").save(raw, format="PNG")
        upload = SimpleUploadedFile("pic.png", raw.getvalue(), content_type="image/png")
        attachment = create_attachment(message=message, upload=upload, order=0)
        files = [decrypt_text(app_key=app.app_key, value=key) for key in (attachment.blob_key, attachment.thumbnail_key)]
        bea.delete()  # ada is the last one in the chat
        assert all(default_storage.exists(name) for name in files)

        def delete_own_data(self, *, user):
            def fail():
                raise OSError("the app's callback fails")

            transaction.on_commit(fail)  # not robust: Django drops every callback registered after it

        monkeypatch.setattr(Policy, "delete_own_data", delete_own_data)
        browser = Client(enforce_csrf_checks=True)
        sign_in(browser, ada)

        response = send(browser, "post", INFO, {"password": PASSWORD, "code": mailed_code(browser)})

        assert (response.status_code, response.json()) == (200, {"code": "Auth.ACCOUNT_DELETED"})
        assert not User.objects.filter(pk=ada.pk).exists()
        assert not Conversation.objects.filter(pk=chat.pk).exists() and not Message.objects.filter(pk=message.pk).exists()
        assert not any(default_storage.exists(name) for name in files)
    finally:
        unregister_messaging_policy(app.app_key)


def test_of_two_pictures_of_one_message_only_the_removed_one_loses_its_files(settings, monkeypatch, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    ada, bea = person(), person("bea@example.test", "Bea", "Bravo")
    register_messaging_app("test-app")
    app = MessagingApp.objects.create(app_key="test-app", keyset_id="test")
    scope = MessagingScope.objects.create(app=app, kind="global")
    register_messaging_policy(app.app_key, ChatPolicy())
    try:
        chat = open_direct(actor=ada, target=bea, app=app, scope=scope)
        message, _ = send_message(actor=bea, conversation=chat, body="two pictures")
        attachments = []
        for order, colour in enumerate(("red", "blue")):
            raw = BytesIO()
            Image.new("RGB", (8, 6), colour).save(raw, format="PNG")
            upload = SimpleUploadedFile(f"{colour}.png", raw.getvalue(), content_type="image/png")
            attachments.append(create_attachment(message=message, upload=upload, order=order))
        gone, kept = [[decrypt_text(app_key=app.app_key, value=key) for key in (item.blob_key, item.thumbnail_key)]
                      for item in attachments]

        def delete_own_data(self, *, user):
            rows = MessageAttachment.objects.filter(pk=attachments[0].pk)
            remove_files_of_rows(rows)
            rows.delete()

        monkeypatch.setattr(Policy, "delete_own_data", delete_own_data)
        browser = Client(enforce_csrf_checks=True)
        sign_in(browser, ada)

        response = send(browser, "post", INFO, {"password": PASSWORD, "code": mailed_code(browser)})

        assert response.status_code == 200 and not User.objects.filter(pk=ada.pk).exists()
        assert not any(default_storage.exists(name) for name in gone)
        assert all(default_storage.exists(name) for name in kept)
    finally:
        unregister_messaging_policy(app.app_key)


def test_files_whose_rows_a_savepoint_of_the_app_brought_back_are_kept(settings, monkeypatch, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    ada, bea = person(), person("bea@example.test", "Bea", "Bravo")
    register_messaging_app("test-app")
    app = MessagingApp.objects.create(app_key="test-app", keyset_id="test")
    scope = MessagingScope.objects.create(app=app, kind="global")
    register_messaging_policy(app.app_key, ChatPolicy())
    try:
        chat = open_direct(actor=ada, target=bea, app=app, scope=scope)
        message, _ = send_message(actor=bea, conversation=chat, body="a picture")
        raw = BytesIO()
        Image.new("RGB", (8, 6), "red").save(raw, format="PNG")
        upload = SimpleUploadedFile("pic.png", raw.getvalue(), content_type="image/png")
        attachment = create_attachment(message=message, upload=upload, order=0)
        files = [decrypt_text(app_key=app.app_key, value=key) for key in (attachment.blob_key, attachment.thumbnail_key)]

        def delete_own_data(self, *, user):
            try:
                with transaction.atomic():
                    delete_message_attachments(message)
                    raise OSError("the app gives up on this step")
            except OSError:
                pass

        monkeypatch.setattr(Policy, "delete_own_data", delete_own_data)
        browser = Client(enforce_csrf_checks=True)
        sign_in(browser, ada)

        response = send(browser, "post", INFO, {"password": PASSWORD, "code": mailed_code(browser)})

        assert response.status_code == 200 and not User.objects.filter(pk=ada.pk).exists()
        assert MessageAttachment.objects.filter(pk=attachment.pk).exists()
        assert all(default_storage.exists(name) for name in files)
    finally:
        unregister_messaging_policy(app.app_key)
