from django.apps import AppConfig

class AssistantConfig(AppConfig):
    name = "django_core_micha.assistant"
    label = "dcm_assistant"
    verbose_name = "DCM Assistant Chat"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from django.core.checks import register
        from . import audit_config  # noqa: F401
        from .dictation_setting import dictation_check
        register(dictation_check)
        from .warmup import start_in_server
        start_in_server()
