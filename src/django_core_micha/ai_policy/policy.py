"""Provider families and the managed-deployment switch of the AI configuration.

The app's configuration itself (release, prices, groups) lives in ``app_config``; this module only holds the
stable provider/family names and the question whether the deployment is centrally managed.
"""

from django.conf import settings

PROVIDER_FAMILIES = {
    "openai": {"astra": "Astra", "sol": "Sol", "terra": "Terra", "luna": "Luna"},
    "claude": {"fable": "Fable", "opus": "Opus", "sonnet": "Sonnet", "haiku": "Haiku"},
}
DRIVER_PROVIDERS = {"openai_api": "openai", "anthropic_api": "claude", "claude_cli": "claude"}


class PolicyError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def policy_enabled():
    return bool(getattr(settings, "DCM_AI_POLICY_ENABLED", False) or
                (getattr(settings, "DCM_AI_POLICY_BASE_URL", "") and
                 getattr(settings, "DCM_AI_POLICY_ENROLLMENT_CREDENTIAL", "")))
