from django.apps import AppConfig
from django.core.checks import register, Error
class BillingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "django_core_micha.billing"
    label = "dcm_billing"
    def ready(self):
        from . import audit_config
        from django_core_micha.ai_policy.checks import paid_declaration_check
        register(paid_declaration_check)  # also without ai_policy; the registry keeps one function once
        @register()
        def billing_config_check(app_configs, **kwargs):
            from django.conf import settings
            errors=[]
            if getattr(settings, "ENV_TYPE", "") not in {"local", "test"}:
                from .config import central_payment_settings
                url, token, environment = central_payment_settings()
                if not url or not token or environment not in {"production", "staging", "local", "test"}:
                    errors.append(Error("BCO payment URL, enrollment credential and valid environment are required.", id="dcm_billing.E005"))
            from .purchase_catalogue import features_setting_problem
            problem = features_setting_problem()
            if problem:
                errors.append(Error(problem, id="dcm_billing.E006"))
            from .config import projects_setting_problem
            problem = projects_setting_problem()
            if problem:
                errors.append(Error(problem, id="dcm_billing.E007"))
            return errors
