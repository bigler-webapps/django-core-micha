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
            try: config=load_billing_config()
            except Exception as exc:
                errors=[Error(str(exc), id="dcm_billing.E001")]
                require_stripe_secrets=True
            else:
                errors=[]
                require_stripe_secrets=any(plan.available for plan in config.plans)
            from .config import load_checkout_contexts
            _, context_errors=load_checkout_contexts()
            errors.extend(Error(message,id="dcm_billing.E002") for message in context_errors)
            if require_stripe_secrets and getattr(settings, "ENV_TYPE", "") not in {"local", "test"}:
                if not getattr(settings, "STRIPE_WEBHOOK_SECRET", ""):
                    errors.append(Error("STRIPE_WEBHOOK_SECRET is required outside local and test environments.", id="dcm_billing.E003"))
                if not getattr(settings, "STRIPE_SECRET_KEY", ""):
                    errors.append(Error("STRIPE_SECRET_KEY is required outside local and test environments.", id="dcm_billing.E004"))
            return errors
