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
        register(checks.paid_declaration_check)

        from django.conf import settings
        from django.db.models.signals import post_delete, pre_delete
        from .guard_deletion import delete_team_calls, delete_user_calls

        user_model = self.apps.get_model(settings.AUTH_USER_MODEL)
        for model in self.apps.get_models():
            if model._meta.concrete_model is user_model._meta.concrete_model:
                pre_delete.connect(delete_user_calls, sender=model)
        if self.apps.is_installed("django_core_micha.billing"):
            post_delete.connect(delete_team_calls, sender="dcm_billing.BillingTeam")
