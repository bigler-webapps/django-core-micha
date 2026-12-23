"""System checks of the AI policy app, run by every app that installs it."""

from django.apps import apps
from django.conf import settings
from django.core.checks import Error

# The one list of settings removed in the joint major: (setting name, work order that removed it).
# Later work orders only append their names here.
REMOVED_SETTINGS = (
    ("DCM_ASSISTANT_USAGE_HOOK", "DCM-BILL-27"),
    ("DCM_AI_USAGE_SETTLEMENT_HOOK", "DCM-BILL-27"),
    ("DCM_BILLING_OPERATOR_ATTESTATION", "DCM-BILL-27"),
    ("DCM_AI_POLICY_GROUP_ONLY", "DCM-BILL-27"),
    ("DCM_AI_POLICY_SHARED_EXTRACTION_DEFAULT", "DCM-BILL-27"),
    ("DCM_RECEIPTS_AI_POLICY_CATALOGUE", "DCM-BILL-32"),
    ("DCM_ASSISTANT_CATALOGUE", "DCM-BILL-31"),
    ("DCM_ASSISTANT_ENTRY_ALLOWED", "DCM-BILL-31"),
    ("DCM_ASSISTANT_AVAILABILITY", "DCM-BILL-31"),
    ("DCM_ASSISTANT_DEFAULT_LEVEL", "DCM-BILL-31"),
    ("DCM_ASSISTANT_MODEL_LEVELS", "DCM-BILL-31"),
    ("DCM_ASSISTANT_COST_TO_TOKENS", "DCM-BILL-31"),
    ("DCM_ASSISTANT_COST_LIMIT", "DCM-BILL-31"),
    ("DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE", "DCM-BILL-31"),
    ("DCM_ASSISTANT_SHARED_SCOPE", "DCM-CHAT-47"),
    ("DCM_ASSISTANT_MASKING_CONTRACT", "DCM-CHAT-47"),
    ("DCM_ASSISTANT_EXECUTION_POLICY", "DCM-CHAT-47"),
    ("DCM_ASSISTANT_EXECUTION_PRICING", "DCM-CHAT-47"),
    ("DCM_ASSISTANT_OPERATOR_ROUTE", "DCM-CHAT-47"),
    ("DCM_ASSISTANT_MASKING_DETECTOR_CHUNK_CHARS", "DCM-CHAT-47"),
    ("DCM_ASSISTANT_MASKING_DETECTOR_TOTAL_TIMEOUT", "DCM-CHAT-47"),
    ("DCM_ASSISTANT_PROTECTED_DERIVED_TEXT", "DCM-CHAT-47"),
    ("DCM_ASSISTANT_PROTECTED_TOOL_POLICY", "DCM-CHAT-47"),
    ("DCM_ASSISTANT_MASKING_DETECTOR_CHALLENGE", "DCM-CHAT-47"),
    ("DCM_ASSISTANT_SETTINGS_ADMIN", "DCM-CHAT-47"),
    ("BCO_PAYMENTS_TOKEN", "DCM-BILL-28"),
    ("DCM_BILLING_PLAN_FEATURES", "DCM-BILL-28"),
    ("DCM_BILLING_FILE", "DCM-BILL-30"),
    ("STRIPE_SECRET_KEY", "DCM-BILL-30"),
    ("STRIPE_WEBHOOK_SECRET", "DCM-BILL-30"),
    ("DCM_BILLING_AUTOMATIC_TAX", "DCM-BILL-30"),
    ("DCM_BILLING_SUCCESS_URL", "DCM-BILL-30"),
    ("DCM_BILLING_CANCEL_URL", "DCM-BILL-30"),
    ("DCM_BILLING_CHECKOUT_CONTEXTS", "DCM-BILL-30"),
    ("DCM_BILLING_TEAM_CONTEXT", "DCM-BILL-30"),
    ("DCM_BILLING_PORTAL_RETURN_URL", "DCM-BILL-30"),
    ("DCM_BILLING_WITHDRAWAL_ENABLED", "DCM-BILL-30"),
    ("DCM_BILLING_DECLARATION_CONFIRM_URL", "DCM-BILL-30"),
    ("DCM_BILLING_CANCELLATION_URL", "DCM-BILL-30"),
    ("DCM_BILLING_REMINDER_ENABLED", "DCM-BILL-30"),
    ("DCM_BILLING_REMINDER_LANGUAGE_FALLBACK", "DCM-BILL-30"),
)


def removed_settings_check(app_configs, **kwargs):
    return [Error(f"{name} was removed by {work_order}; delete it from the settings.", id="dcm_ai_policy.E001")
            for name, work_order in REMOVED_SETTINGS if hasattr(settings, name)]


def paid_declaration_check(app_configs, **kwargs):
    """``DCM_AI_PAID`` is true or false; a paid app needs the billing app to debit its tokens."""
    declared = getattr(settings, "DCM_AI_PAID", False)
    if type(declared) is not bool:
        return [Error("DCM_AI_PAID must be True or False; it is not read from the environment.",
                      id="dcm_ai_policy.E003")]
    if declared and not apps.is_installed("django_core_micha.billing"):
        return [Error("DCM_AI_PAID is True but django_core_micha.billing is not installed, so no token could be "
                      "debited.", id="dcm_ai_policy.E002")]
    return []
