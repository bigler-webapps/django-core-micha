from django.conf import settings


def central_payment_settings():
    """Read the central payment connection lazily; the app's one credential is its enrollment credential."""
    return (getattr(settings, "BCO_PAYMENTS_URL", ""),
            getattr(settings, "DCM_AI_POLICY_ENROLLMENT_CREDENTIAL", ""),
            getattr(settings, "BCO_PAYMENTS_ENVIRONMENT", ""))
