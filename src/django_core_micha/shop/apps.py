from django.apps import AppConfig
from django.core.checks import Error, register


class ShopConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "django_core_micha.shop"
    label = "dcm_shop"

    def ready(self):
        register(shop_config_check)  # the registry keeps one function once


def shop_config_check(app_configs, **kwargs):
    from django.conf import settings

    from django_core_micha.billing.config import central_payment_settings

    from .config import is_test_env, reactions_setting_problem

    errors = []
    if getattr(settings, "DCM_SHOP_TEST_TRANSPORT", False) and not is_test_env():
        errors.append(Error("DCM_SHOP_TEST_TRANSPORT is allowed only in local and test environments.",
                            id="dcm_shop.E001"))
    problem = reactions_setting_problem()
    if problem:
        errors.append(Error(problem, id="dcm_shop.E002"))
    if not is_test_env():  # the subscription module, which checks the connection too, need not be installed
        url, token, environment = central_payment_settings()
        if (not url or not token or environment not in {"production", "staging", "local", "test"}
                or not getattr(settings, "DCM_BILLING_APP", "")):
            errors.append(Error("BCO payment URL, enrollment credential, app key (DCM_BILLING_APP) and a valid "
                                "environment are required.", id="dcm_shop.E003"))
    return errors
