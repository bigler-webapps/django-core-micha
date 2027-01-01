"""The shop settings, read lazily: environment, test transport, return destination and the app's reactions."""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import import_string

from django_core_micha.billing.config import central_payment_settings

REACTION_NAMES = ("paid", "ended", "refunded", "disputed", "failed", "unknown_paid", "late_money")
TEST_ENV_TYPES = ("local", "test")


def current_environment():
    """The environment whose rows this installation works on."""
    return central_payment_settings()[2]


def is_test_env():
    return getattr(settings, "ENV_TYPE", "") in TEST_ENV_TYPES


def uses_test_transport():
    """Whether the double answers for BCO; refused when used outside local and test environments."""
    if not getattr(settings, "DCM_SHOP_TEST_TRANSPORT", False):
        return False
    if not is_test_env():
        raise ImproperlyConfigured("DCM_SHOP_TEST_TRANSPORT is forbidden outside local/test")
    return True


def return_context():
    return getattr(settings, "DCM_SHOP_RETURN_CONTEXT", "shop")


def reactions_object():
    value = getattr(settings, "DCM_SHOP_REACTIONS", None)
    if value in (None, ""):
        raise ImproperlyConfigured("DCM_SHOP_REACTIONS is not set")
    return import_string(value) if isinstance(value, str) else value


def reactions_setting_problem():
    """Why ``DCM_SHOP_REACTIONS`` is unusable, or ``""``."""
    try:
        named = reactions_object()
    except ImproperlyConfigured as exc:
        return f"{exc}."
    except Exception as exc:
        return f"DCM_SHOP_REACTIONS cannot be loaded ({type(exc).__name__})."
    if isinstance(named, type) or not all(callable(getattr(named, name, None)) for name in REACTION_NAMES):
        return f"DCM_SHOP_REACTIONS must name an object, not a class, with {', '.join(REACTION_NAMES)}."
    return ""
