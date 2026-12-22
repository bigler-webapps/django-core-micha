import pytest

from django_core_micha.ai_policy.resolver import resolve_workload
from django_core_micha.ai_policy.tests.ai_config_support import store_config

pytestmark = pytest.mark.django_db

MODEL = {"id": "same", "family": "openai", "tier": "standard", "efforts": ["low"], "default_effort": "low"}


@pytest.fixture
def accounts(settings):
    """Two provider accounts of the app, each with its own credential setting, and an unrelated legacy key."""
    settings.DCM_AI_POLICY_SOURCES = {
        "acct-a": {"driver": "openai_api", "label": "Account A", "credential_setting": "ACCOUNT_A_KEY"},
        "acct-b": {"driver": "openai_api", "label": "Account B", "credential_setting": "ACCOUNT_B_KEY"},
    }
    settings.ACCOUNT_A_KEY = "a-secret"
    settings.ACCOUNT_B_KEY = "b-secret"
    settings.OPENAI_API_KEY = "legacy-secret"
    return settings


def _release(account):
    store_config(models=[MODEL], providers={"openai": account}, default_model="same")


def test_resolver_keeps_the_source_identity_of_the_account_the_state_names(accounts):
    _release("acct-a")
    first = resolve_workload(None, model="same", effort="low")
    assert first.source_id == "acct-a" and first.credential == "a-secret"
    assert first.source_label == "Account A" and "a-secret" not in repr(first)
    _release("acct-b")  # a changed account in the state is the account of the next resolution
    second = resolve_workload(None, effort="low")
    assert second.source_id == "acct-b" and second.credential == "b-secret"
    assert "legacy-secret" not in (first.credential, second.credential)


def test_resolver_never_falls_back_to_a_legacy_credential(accounts):
    _release("acct-b")
    accounts.ACCOUNT_B_KEY = ""
    with pytest.raises(ValueError) as error:
        resolve_workload(None, model="same", effort="low")
    assert str(error.value) == "invalid_selection"
    with pytest.raises(ValueError) as error:
        resolve_workload(None)
    assert str(error.value) == "unavailable"
