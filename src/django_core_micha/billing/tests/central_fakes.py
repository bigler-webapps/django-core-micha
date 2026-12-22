"""Reusable synthetic catalogue and feature declaration helpers."""


def subscription_entry(product_id="personal", *, features=("chat",), tokens=100):
    return {"id": product_id, "kind": "personal_monthly", "name": product_id, "prices": {"chf": 1000},
            "tokens": tokens, "features": list(features)}


def seed_entries(*entries, app_id="test-app", environment="test"):
    """Store an app configuration state whose catalogue holds ``entries``."""
    from django_core_micha.ai_policy.tests.ai_config_support import store_config
    return store_config(app_id=app_id, environment=environment, catalogue=list(entries))


def declare_features(settings, *keys):
    settings.DCM_BILLING_FEATURES = [{"key": key, "label": key.title()} for key in keys]
