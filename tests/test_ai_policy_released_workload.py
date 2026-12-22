"""``resolve_workload`` without rows chooses among the released models of the stored configuration state."""

import pytest
from django.test import override_settings

from django_core_micha.ai_policy.resolver import resolve_workload
from django_core_micha.ai_policy.tests.ai_config_support import store_config

pytestmark = pytest.mark.django_db

MODELS = [
    {"id": "gpt-a", "family": "openai", "tier": "standard", "efforts": ["low", "high"], "default_effort": "low"},
    {"id": "gpt-b", "family": "openai", "tier": "gross", "efforts": ["medium"], "default_effort": "medium"},
    {"id": "claude-a", "family": "claude", "tier": "standard", "efforts": ["low"], "default_effort": "low"},
]


@pytest.fixture(autouse=True)
def released():
    store_config(models=MODELS, providers={"openai": "acct-openai", "claude": "acct-claude"}, default_model="gpt-b")
    with override_settings(
        DCM_AI_POLICY_SOURCES={"acct-openai": {"credential_setting": "OPENAI_ACCOUNT_KEY"},
                               "acct-claude": {"credential_setting": "CLAUDE_ACCOUNT_KEY"}},
        OPENAI_ACCOUNT_KEY="openai-secret", CLAUDE_ACCOUNT_KEY="claude-secret",
    ):
        yield


def test_a_released_model_and_effort_are_chosen():
    chosen = resolve_workload(None, model="gpt-a", effort="high")
    assert (chosen.model, chosen.effort, chosen.driver) == ("gpt-a", "high", "openai_api")


@pytest.mark.parametrize("request_", [{"model": "unreleased"}, {"model": "gpt-a", "effort": "max"},
                                      {"effort": "high"}])
def test_an_unreleased_model_or_effort_is_refused(request_):
    # The default model (gpt-b) releases only "medium", so "high" without a model is refused as well.
    with pytest.raises(ValueError, match="invalid_selection"):
        resolve_workload(None, **request_)


def test_without_a_request_the_default_model_and_default_effort_are_used():
    chosen = resolve_workload(None)
    assert (chosen.model, chosen.effort) == ("gpt-b", "medium")


def test_the_provider_account_comes_from_the_state_providers_for_the_family():
    openai, claude = resolve_workload(None, model="gpt-a"), resolve_workload(None, model="claude-a")
    assert (openai.source_id, openai.credential) == ("acct-openai", "openai-secret")
    assert (claude.source_id, claude.credential, claude.driver) == ("acct-claude", "claude-secret", "anthropic_api")
    assert "claude-secret" not in repr(claude)


def test_a_source_configured_as_not_eligible_is_never_chosen():
    sources = {"acct-openai": {"credential_setting": "OPENAI_ACCOUNT_KEY", "eligible": False},
               "acct-claude": {"credential_setting": "CLAUDE_ACCOUNT_KEY"}}
    with override_settings(DCM_AI_POLICY_SOURCES=sources):
        assert resolve_workload(None).model == "claude-a"  # the default (gpt-b) is skipped with its account
        with pytest.raises(ValueError, match="invalid_selection"):
            resolve_workload(None, model="gpt-a")
        with override_settings(DCM_AI_POLICY_SOURCES={"acct-openai": sources["acct-openai"]}):
            with pytest.raises(ValueError, match="unavailable"):
                resolve_workload(None)


def test_the_user_dependent_source_hook_can_exclude_a_provider_account():
    calls = []

    def hook(user, source):
        calls.append((user, source))
        return source != "acct-openai"

    with override_settings(DCM_AI_POLICY_SOURCE_ELIGIBLE=hook):
        assert resolve_workload("someone").model == "claude-a"
        with pytest.raises(ValueError, match="invalid_selection"):
            resolve_workload("someone", model="gpt-b")
    assert ("someone", "acct-openai") in calls


@pytest.mark.parametrize("sources,settings_", [
    ({"acct-openai": {"credential_setting": "OPENAI_ACCOUNT_KEY", "driver": "anthropic_api"}},
     {"OPENAI_ACCOUNT_KEY": "openai-secret"}),
    ({"acct-openai": {"credential_setting": "OPENAI_ACCOUNT_KEY"}}, {"OPENAI_ACCOUNT_KEY": ""}),
])
def test_a_driver_mismatch_or_empty_credential_refuses(sources, settings_):
    with override_settings(DCM_AI_POLICY_SOURCES=sources, **settings_):
        with pytest.raises(ValueError, match="invalid_selection"):
            resolve_workload(None, model="gpt-a")
        with pytest.raises(ValueError, match="unavailable"):
            resolve_workload(None)  # the default model gpt-b is served by the refused account


def test_a_family_without_a_provider_account_is_skipped():
    store_config(models=MODELS, providers={"claude": "acct-claude"}, default_model="gpt-b")
    assert resolve_workload(None).model == "claude-a"
    with pytest.raises(ValueError, match="invalid_selection"):
        resolve_workload(None, model="gpt-a")
    store_config(models=MODELS[:2], providers={"claude": "acct-claude"}, default_model="gpt-b")
    with pytest.raises(ValueError, match="unavailable"):
        resolve_workload(None)


def test_the_eligibility_filter_limits_the_released_models():
    chosen = resolve_workload(None, eligible=lambda _user, row: row["driver"] == "anthropic_api")
    assert chosen.model == "claude-a"
    with pytest.raises(ValueError, match="invalid_selection"):
        resolve_workload(None, model="gpt-a", eligible=lambda _user, row: row["driver"] == "anthropic_api")
    with pytest.raises(ValueError, match="unavailable"):
        resolve_workload(None, eligible=lambda _user, row: False)
