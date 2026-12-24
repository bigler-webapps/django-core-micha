from django.apps import AppConfig


class OfflineConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "django_core_micha.offline"
    label = "django_core_micha_offline"
    verbose_name = "Offline support"

    def ready(self):
        from . import checks  # noqa: F401  (registers the system check)
