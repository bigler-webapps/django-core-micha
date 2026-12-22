from django.apps import AppConfig
from django.core.checks import register, Error
class BillingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "django_core_micha.billing"
    label = "dcm_billing"
    def ready(self):
        from . import audit_config
        @register()
        def billing_config_check(app_configs, **kwargs):
            from django.conf import settings
            from .config import load_billing_config
            try: config=load_billing_config(include_published_plans=False)
            except Exception as exc:
                errors=[Error(str(exc), id="dcm_billing.E001")]
                require_stripe_secrets=True
                central=False
            else:
                errors=[]
                central=config.currency is None
                require_stripe_secrets=not central and any(plan.available for plan in config.plans)
            from .config import load_checkout_contexts
            _, context_errors=load_checkout_contexts()
            errors.extend(Error(message,id="dcm_billing.E002") for message in context_errors)
            if require_stripe_secrets and getattr(settings, "ENV_TYPE", "") not in {"local", "test"}:
                if not getattr(settings, "STRIPE_WEBHOOK_SECRET", ""):
                    errors.append(Error("STRIPE_WEBHOOK_SECRET is required outside local and test environments.", id="dcm_billing.E003"))
                if not getattr(settings, "STRIPE_SECRET_KEY", ""):
                    errors.append(Error("STRIPE_SECRET_KEY is required outside local and test environments.", id="dcm_billing.E004"))
            if central and getattr(settings, "ENV_TYPE", "") not in {"local", "test"}:
                from .config import central_payment_settings
                url, token, environment = central_payment_settings()
                if not url or not token or environment not in {"production", "staging", "local", "test"}:
                    errors.append(Error("BCO payment URL, enrollment credential and valid environment are required.", id="dcm_billing.E005"))
            from .purchase_catalogue import features_setting_problem
            problem = features_setting_problem()
            if problem:
                errors.append(Error(problem, id="dcm_billing.E006"))
            return errors
