import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model

from django_core_micha.assistant import model_choice

from .release_support import CLAUDE_MODEL, OPENAI_MODEL, release, superuser  # noqa: F401

pytestmark = pytest.mark.django_db

PROVIDERS = {"openai": "acct-a", "claude": "acct-b"}


def _accounts(settings):
    """Two provider accounts, each with the credential setting the app keeps for it."""
    settings.DCM_AI_POLICY_ENABLED = True
    settings.DCM_AI_POLICY_SOURCES = {
        "acct-a": {"label": "Account A", "credential_setting": "ACCOUNT_A_KEY"},
        "acct-b": {"label": "Account B", "credential_setting": "ACCOUNT_B_KEY"},
    }
    settings.ACCOUNT_A_KEY, settings.ACCOUNT_B_KEY = "a-secret", "b-secret"


@pytest.fixture
def managed(release, settings):
    release(models=[OPENAI_MODEL, CLAUDE_MODEL], providers=dict(PROVIDERS))
    _accounts(settings)


def test_managed_completion_uses_the_provider_account_of_the_family_and_respects_local_restriction(
        managed, monkeypatch, settings):
    from django_core_micha.assistant import completion
    from django_core_micha.assistant.drivers.base import DriverError

    calls = []

    class FakeDriver:
        async def stream(self, **kwargs):
            calls.append((kwargs["model"], kwargs["credential"]))
            yield {"type": "delta", "text": "synthetic result"}

    monkeypatch.setattr(completion, "_make_driver", lambda *_: FakeDriver())
    user = get_user_model().objects.create_user(username="managed-completion")
    complete = async_to_sync(completion.acomplete)
    complete(user, prompt="synthetic", model=CLAUDE_MODEL)
    complete(user, prompt="synthetic")  # the default model: the first released one
    settings.DCM_AI_POLICY_SOURCE_ELIGIBLE = lambda _user, source: source != "acct-b"
    with pytest.raises(DriverError, match="invalid_selection"):
        complete(user, prompt="synthetic", model=CLAUDE_MODEL)
    assert calls == [(CLAUDE_MODEL, "b-secret"), (OPENAI_MODEL, "a-secret")]


def test_a_model_whose_provider_account_has_no_credential_is_not_offered(release, settings):
    user = get_user_model().objects.create_user(username="managed-offer")

    def offered():
        return [row["id"] for row in model_choice.released_models(user)]

    release(models=[OPENAI_MODEL, CLAUDE_MODEL], providers=dict(PROVIDERS))
    _accounts(settings)
    assert offered() == [OPENAI_MODEL, CLAUDE_MODEL]
    settings.ACCOUNT_B_KEY = ""
    assert offered() == [OPENAI_MODEL]
    settings.ACCOUNT_B_KEY = "b-secret"
    release(models=[OPENAI_MODEL, CLAUDE_MODEL], providers={"openai": "acct-a", "claude": "acct-unknown"})
    _accounts(settings)
    assert offered() == [OPENAI_MODEL]
    release(models=[OPENAI_MODEL, CLAUDE_MODEL], providers={"claude": "acct-b"})
    _accounts(settings)
    assert offered() == [CLAUDE_MODEL]  # a family without a provider account has no model


def test_the_subscription_route_is_open_to_the_operator_only_while_the_switch_is_on(release):
    user = get_user_model().objects.create_user(username="managed-route-user")
    operator = superuser("managed-route-operator")

    def routes(who):
        return {row["id"]: row["route"] for row in model_choice.released_models(who)}

    release(models=[OPENAI_MODEL, CLAUDE_MODEL], operator_subscription=True)
    assert routes(operator) == {OPENAI_MODEL: "api", CLAUDE_MODEL: "subscription"}
    assert routes(user) == {OPENAI_MODEL: "api", CLAUDE_MODEL: "api"}
    release(models=[OPENAI_MODEL, CLAUDE_MODEL], operator_subscription=False)
    assert routes(operator) == {OPENAI_MODEL: "api", CLAUDE_MODEL: "api"}
