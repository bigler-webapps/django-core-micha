"""Shared fixtures of the AI configuration tests: a valid endpoint body and a way to store it."""

PRICE = {"usd_per_million_input": 2, "usd_per_million_output": 10,
         "tokens_per_million_input": 1000, "tokens_per_million_output": 5000}
SELLING = [{"key": "tokens-100"}]


def config_body(**overrides):
    body = {
        "app_id": "test-app",
        "environment": "test",
        "served": True,
        "models": [{"id": "m-std", "family": "openai", "tier": "standard",
                    "efforts": ["low", "high"], "default_effort": "low"}],
        "providers": {"openai": "acct-1"},
        "default_model": "m-std",
        "operator_subscription": False,
        "groups": {"user": {"monthly_cap_usd": 10}, "privileged": {"monthly_cap_usd": 20},
                   "operator": {"monthly_cap_usd": 30}},
        "prices": {"m-std": dict(PRICE)},
        "catalogue": [],
        "unknown_future_field": {"ignored": True},
    }
    body.update(overrides)
    return body


def caps(user=10, privileged=20, operator=30):
    return {"user": {"monthly_cap_usd": user}, "privileged": {"monthly_cap_usd": privileged},
            "operator": {"monthly_cap_usd": operator}}


def store_config(**overrides):
    """Store a state as a received copy (no BCO configured, no local file)."""
    from django_core_micha.ai_policy.app_config import validate_config
    from django_core_micha.ai_policy.models import AIConfigState

    checked = validate_config(config_body(**overrides))
    AIConfigState.objects.update_or_create(pk=1, defaults={
        "app_id": checked["app_id"], "environment": checked["environment"], "etag": "e", "body": checked})
    return checked
