from django.apps import AppConfig


class MessagingConfig(AppConfig):
    name = "django_core_micha.messaging"
    label = "django_core_micha_messaging"
    verbose_name = "Platform Messaging"

    def ready(self):
        from django.conf import settings
        from django.db.models.signals import post_delete, pre_delete

        from .deleted_accounts import delete_chats_without_people, remember_direct_chats

        # Private chats of a deleted account, however the account is deleted.
        user_model = self.apps.get_model(settings.AUTH_USER_MODEL)
        pre_delete.connect(remember_direct_chats, sender=user_model, dispatch_uid="dcm_messaging_remember_direct_chats")
        post_delete.connect(delete_chats_without_people, sender=user_model, dispatch_uid="dcm_messaging_delete_empty_direct_chats")
