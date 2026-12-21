from django.conf import settings


def subscription_credential():
    """The key of the Claude subscription route; API credentials come from the resolved workload only."""
    return getattr(settings, "CLAUDE_CODE_OAUTH_TOKEN", "")
