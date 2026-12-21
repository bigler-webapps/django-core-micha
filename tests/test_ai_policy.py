import pytest
from django.test import override_settings

from django_core_micha.ai_policy.resolver import resolve_workload

pytestmark = pytest.mark.django_db


@pytest.fixture
def managed_settings(monkeypatch):
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.find_spec", lambda package: object() if package == "openai" else None)
    return override_settings(
        DCM_AI_POLICY_ENABLED=True,
        DCM_AI_POLICY_APP_ID="bigler-consult",
        DCM_AI_POLICY_ENVIRONMENT="staging",
        DCM_AI_POLICY_SOURCES={
            "acct-a": {"driver": "openai_api", "label": "Account A", "credential_setting": "ACCOUNT_A_KEY"},
            "acct-b": {"driver": "openai_api", "label": "Account B", "credential_setting": "ACCOUNT_B_KEY"},
        },
        ACCOUNT_A_KEY="a-secret",
        ACCOUNT_B_KEY="b-secret",
    )


def test_resolver_keeps_source_identity_and_never_uses_legacy_credential(managed_settings):
    rows = [
        {"source_id": "acct-a", "driver": "openai_api", "model": "same", "efforts": ["low"]},
        {"source_id": "acct-b", "driver": "openai_api", "model": "same", "efforts": ["low"]},
    ]
    with managed_settings:
        first = resolve_workload(None, rows=rows, effort="low")
        explicit = resolve_workload(None, rows=rows, source="acct-b", model="same", effort="low")
        assert first.source_id == "acct-a" and first.credential == "a-secret"
        assert "a-secret" not in repr(first)
        assert explicit.source_id == "acct-b" and explicit.credential == "b-secret"
        with override_settings(ACCOUNT_B_KEY=""):
            with pytest.raises(ValueError) as error:
                resolve_workload(None, rows=rows, source="acct-b", model="same", effort="low")
        assert str(error.value) == "invalid_selection"
