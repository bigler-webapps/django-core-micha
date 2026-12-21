import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

pytestmark = pytest.mark.django_db


@pytest.fixture
def managed(monkeypatch):
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.find_spec", lambda package: object() if package == "openai" else None)
    rows = [
        {"source_id": "acct-a", "driver": "openai_api", "model": "same", "name": "A same",
         "efforts": ["low"], "billing": "pay_per_use", "default": True},
        {"source_id": "acct-b", "driver": "openai_api", "model": "same", "name": "B same",
         "efforts": ["low"], "billing": "pay_per_use"},
    ]
    settings = override_settings(
        DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID="bigler-consult",
        DCM_AI_POLICY_ENVIRONMENT="staging",
        DCM_AI_POLICY_SOURCES={
            "acct-a": {"label": "Account A", "credential_setting": "ACCOUNT_A_KEY"},
            "acct-b": {"label": "Account B", "credential_setting": "ACCOUNT_B_KEY"},
        },
        ACCOUNT_A_KEY="a-secret", ACCOUNT_B_KEY="b-secret", OPENAI_API_KEY="legacy",
        DCM_ASSISTANT_CATALOGUE=rows,
    )
    with settings:
        yield


def test_managed_completion_uses_selected_account_and_respects_local_restriction(managed, monkeypatch):
    from django_core_micha.assistant import completion
    from django_core_micha.assistant.drivers.base import DriverError

    calls = []

    class FakeDriver:
        async def stream(self, **kwargs):
            calls.append((kwargs["source_id"], kwargs["credential"]))
            yield {"type": "delta", "text": "synthetic result"}

    monkeypatch.setattr(completion, "_make_driver", lambda *_: FakeDriver())
    user = get_user_model().objects.create_user(username="managed-completion")
    complete = async_to_sync(completion.acomplete)
    complete(user, prompt="synthetic", entry="acct-b:same")
    complete(user, prompt="synthetic")
    with override_settings(DCM_ASSISTANT_ENTRY_ALLOWED=lambda _user, row: row["source_id"] != "acct-b"):
        with pytest.raises(DriverError, match="invalid_selection"):
            complete(user, prompt="synthetic", entry="acct-b:same")
    assert calls == [("acct-b", "b-secret"), ("acct-a", "a-secret")]


def test_managed_rows_need_a_configured_provider_account(managed):
    from django_core_micha.ai_policy.resolver import local_rows

    with override_settings(ACCOUNT_B_KEY=""):
        rows = local_rows([{"source_id": "acct-a", "driver": "openai_api", "model": "same"},
                           {"source_id": "acct-b", "driver": "openai_api", "model": "same"},
                           {"source_id": "acct-unknown", "driver": "openai_api", "model": "same"}])
    assert [row["source_id"] for row in rows] == ["acct-a"]


def test_credentialless_cli_availability_requires_local_binary(monkeypatch, settings):
    from django_core_micha.ai_policy import resolver
    settings.DCM_AI_POLICY_ENABLED = True
    settings.DCM_AI_POLICY_SOURCES = {"cli": {"driver": "claude_cli"}}
    monkeypatch.setattr(resolver, "which", lambda name: "/synthetic/claude")
    row = {"source_id": "cli", "driver": "claude_cli"}
    assert not resolver.source_available(row)
    row["grant_revision"] = "7"
    assert resolver.source_available(row)
    monkeypatch.setattr(resolver, "which", lambda name: None)
    assert not resolver.source_available(row)
