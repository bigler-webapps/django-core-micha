"""The one place assistant tests get a model release: a stored configuration state and the provider credentials.

``install_release`` stores the state as a received copy and sets the credential settings the central release
reads (``DCM_AI_POLICY_SOURCES`` maps a provider account to the setting that holds its key). Model fakes that
replace ``_make_driver`` never reach the guard; tests of the real drivers see real ``AIGuardReservation`` rows.
"""
import pytest
from django.contrib.auth import get_user_model

from django_core_micha.ai_policy.tests.ai_config_support import PRICE, caps as group_caps, store_config

OPENAI_MODEL = "gpt-4o-mini"
CLAUDE_MODEL = "claude-sonnet-5-5"
PRICES = {OPENAI_MODEL: dict(PRICE), CLAUDE_MODEL: dict(PRICE)}
EFFORTS = ["low", "medium", "high", "max"]
ACCOUNTS = {"openai": "acct-openai", "claude": "acct-claude"}
CREDENTIALS = {"OPENAI_API_KEY": "sk-test-openai", "ANTHROPIC_API_KEY": "sk-test-anthropic",
               "CLAUDE_CODE_OAUTH_TOKEN": "oauth-test"}
GENEROUS_CAPS = group_caps(1000, 1000, 1000)


def model_row(model_id=OPENAI_MODEL, *, family=None, tier="standard", efforts=None, default_effort="medium"):
    """One released model; the family is read from the id unless given."""
    efforts = list(EFFORTS if efforts is None else efforts)
    family = family or ("claude" if model_id.startswith("claude") else "openai")
    return {"id": model_id, "family": family, "tier": tier, "efforts": efforts,
            "default_effort": default_effort if default_effort in efforts else efforts[0]}


def install_release(settings, *, models=None, default=None, operator_subscription=False, served=True,
                    caps=None, **extra):
    """Store the state and set the credentials; returns the stored state.

    ``models`` is a list of ids or of model rows (default: the openai model). ``default`` is the default model
    id (default: the first model). ``caps`` is ``group_caps(...)`` and generous unless a test lowers it.
    ``extra`` overrides any other key of the state (``providers``, ``prices``, ``groups`` ...).
    """
    rows = [model_row(item) if isinstance(item, str) else item for item in (models or [OPENAI_MODEL])]
    body = {"models": rows, "providers": dict(ACCOUNTS), "default_model": default or rows[0]["id"],
            "operator_subscription": operator_subscription, "served": served,
            "groups": dict(GENEROUS_CAPS if caps is None else caps),
            "prices": {row["id"]: dict(PRICE) for row in rows}}
    body.update(extra)
    state = store_config(**body)
    settings.DCM_AI_POLICY_SOURCES = {"acct-openai": {"credential_setting": "OPENAI_API_KEY"},
                                      "acct-claude": {"credential_setting": "ANTHROPIC_API_KEY"}}
    for name, value in CREDENTIALS.items():
        setattr(settings, name, value)
    return state


@pytest.fixture
def release(settings, db):
    """``release(**options)`` installs a release bound to the ``settings`` fixture (reverted after the test)."""
    def install(**options):
        return install_release(settings, **options)
    return install


@pytest.fixture
def released(release):
    """The synthetic model released and priced, so the real guard admits the driver requests of a test."""
    release(models=["synthetic-model"])


class AnthropicStream:
    """A fake Anthropic message stream: ``events`` to iterate, ``message`` as the final message."""
    def __init__(self, events, message): self.events, self.message = events, message
    async def __aenter__(self): return self
    async def __aexit__(self, *_): return None
    def __aiter__(self):
        async def generate():
            for event in self.events: yield event
        return generate()
    async def get_final_message(self): return self.message


def superuser(username="operator-user"):
    return get_user_model().objects.create_user(username=username, password="secret", is_superuser=True,
                                                is_active=True)
