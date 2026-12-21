from django.apps import AppConfig
from django.core.checks import register


class AIPolicyConfig(AppConfig):
    name = "django_core_micha.ai_policy"
    label = "dcm_ai_policy"
    verbose_name = "DCM AI policy"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import checks

        register(checks.removed_settings_check)
        register(checks.selling_requires_billing_check)
