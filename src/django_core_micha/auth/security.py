# src/django_core_micha/auth/security.py
import logging
from django.conf import settings
from allauth.mfa.models import Authenticator
from django_core_micha.auth.access import is_subject_to_admin_auth_policy
from django_core_micha.auth.recovery import RecoveryRequest
from django_core_micha.auth.policy import get_policy_state, AUTH_FACTOR_TWO
from django.core.mail import send_mail
from django.db.models import Prefetch
from django.urls import reverse

logger = logging.getLogger(__name__)


def get_security_level(request) -> str:
    """
    Returns the current security level for this request.
    """
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return "anon"
    return request.session.get("auth_level", settings.SECURITY_DEFAULT_LEVEL)


def set_security_level(request, level: str) -> None:
    """
    Stores the security level in the session if the user is authenticated.
    """
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return
    if level not in settings.SECURITY_LEVELS:
        logger.warning("Attempt to set invalid security level: %s", level)
        return
    request.session["auth_level"] = level
    # Invalidate the per-request admin-policy memo (see permissions._admin_policy_satisfied)
    if hasattr(request, "_dcm_admin_policy_cache"):
        del request._dcm_admin_policy_cache


def is_level_sufficient(current: str, required: str) -> bool:
    """
    Compares two levels based on SECURITY_LEVELS order.
    """
    levels = list(settings.SECURITY_LEVELS)
    try:
        return levels.index(current) >= levels.index(required)
    except ValueError:
        return False


def get_required_auth_factor_count_for_user(user, policy=None) -> int:
    policy_state = get_policy_state(policy)
    if is_subject_to_admin_auth_policy(user):
        return int(policy_state.admin_required_auth_factor_count)
    return int(policy_state.required_auth_factor_count)


def get_required_security_level_for_user(user, policy=None) -> str:
    if int(get_required_auth_factor_count_for_user(user, policy=policy)) >= AUTH_FACTOR_TWO:
        return "strong"
    return getattr(settings, "SECURITY_DEFAULT_LEVEL", "basic")


def is_user_security_sufficient(user, request=None, policy=None) -> bool:
    if not user or not user.is_authenticated:
        return False
    current_level = (
        get_security_level(request)
        if request is not None
        else getattr(settings, "SECURITY_DEFAULT_LEVEL", "basic")
    )
    return is_level_sufficient(
        current_level,
        get_required_security_level_for_user(user, policy=policy),
    )


PRELOADED_FACTORS_ATTR = "_dcm_preloaded_authenticators"


def prefetch_second_factors() -> Prefetch:
    """Prefetch for a list queryset: the second factors of all listed people in one query."""
    return Prefetch(
        "authenticator_set",
        queryset=Authenticator.objects.only("user_id", "type"),
        to_attr=PRELOADED_FACTORS_ATTR,
    )


def get_preloaded_authenticator_types(user) -> set | None:
    """The factor types a list query loaded for this person, or None if it did not."""
    preloaded = getattr(user, PRELOADED_FACTORS_ATTR, None)
    if preloaded is None:
        return None
    return {authenticator.type for authenticator in preloaded}


def get_user_security_state(user, request=None, *, authenticator_types=None) -> dict:
    """
    Beschreibt, wie 'sicher' die aktuelle Session im Vergleich zur Projektpolicy ist.

    ``authenticator_types`` is only for list rows whose factors were loaded for all
    listed people at once; every other caller reads them from the database.
    """
    if not user or not user.is_authenticated:
        return {
            "required_level": "anon",
            "current_level": "anon",
            "has_totp": False,
            "has_webauthn": False,
            "has_recovery_codes": False,
            "requires_additional_security": False,
        }

    policy_state = get_policy_state()
    effective_required_auth_factor_count = get_required_auth_factor_count_for_user(
        user,
        policy=policy_state,
    )
    required_level = get_required_security_level_for_user(user, policy=policy_state)

    # 2. Aktuelles Session-Level
    if request is not None:
        current_level = get_security_level(request)
    else:
        # Fallback, falls kein Request im Kontext
        current_level = "basic"

    # 3. Vorhandene MFA-Authenticators (nur Info)
    if authenticator_types is None:
        authenticator_types = set(
            Authenticator.objects.filter(user=user).values_list("type", flat=True)
        )
    has_totp = Authenticator.Type.TOTP.value in authenticator_types
    has_webauthn = Authenticator.Type.WEBAUTHN.value in authenticator_types
    has_recovery = Authenticator.Type.RECOVERY_CODES.value in authenticator_types

    # 4. Mismatch zwischen Policy und Session?
    #    Wenn Policy 'strong' verlangt, Session aber noch nicht strong ist,
    #    dann soll das Frontend einen Hinweis zeigen / auf Security-Tab umleiten.
    has_any_second_factor = has_totp or has_webauthn or has_recovery
    requires_additional = False
    if int(effective_required_auth_factor_count) >= AUTH_FACTOR_TWO:
        requires_additional = (not has_any_second_factor) or (
            not is_level_sufficient(current_level, "strong")
        )
    elif required_level == "strong":
        requires_additional = not is_level_sufficient(current_level, "strong")

    return {
        "required_level": required_level,
        "current_level": current_level,
        "has_totp": has_totp,
        "has_webauthn": has_webauthn,
        "has_recovery_codes": has_recovery,
        "required_auth_factor_count": int(effective_required_auth_factor_count),
        "base_required_auth_factor_count": int(policy_state.required_auth_factor_count),
        "admin_required_auth_factor_count": int(policy_state.admin_required_auth_factor_count),
        "is_subject_to_admin_auth_policy": bool(is_subject_to_admin_auth_policy(user)),
        "requires_additional_security": requires_additional,
    }

def create_recovery_request_for_user(request, message: str = "") -> RecoveryRequest:
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        raise ValueError("User must be authenticated to create a recovery request.")

    rr = RecoveryRequest.objects.create(
        user=user,
        message=message or "",
    )

    # Session auf 'recovery' setzen
    set_security_level(request, "recovery")

    return rr


