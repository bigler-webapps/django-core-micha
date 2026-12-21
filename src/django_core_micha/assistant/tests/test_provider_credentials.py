"""The provider credential of a call is the key of the account the stored state names for the model's family.

``DCM_AI_POLICY_SOURCES`` maps an account to the setting that holds its key. The SDK constructors are faked and record
the ``api_key`` they receive, so the tests see which credential a completion or a turn really used. A refusal (no key,
unknown setting, unmapped account) happens before any SDK client is built.
"""
from types import SimpleNamespace as NS

import pytest
from anthropic.types import Message, Usage
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from openai.types.responses import Response, ResponseCompletedEvent, ResponseTextDeltaEvent, ResponseUsage

from django_core_micha.assistant import completion, model_choice, turns
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.models import AssistantChat, AssistantTurn

from .release_support import ACCOUNTS, CLAUDE_MODEL, CREDENTIALS, OPENAI_MODEL, release  # noqa: F401

pytestmark = pytest.mark.django_db

OPENAI_KEY, CLAUDE_KEY = CREDENTIALS["OPENAI_API_KEY"], CREDENTIALS["ANTHROPIC_API_KEY"]
SECOND_ACCOUNT, SECOND_KEY = "acct-openai-2", "sk-test-openai-second"
BOTH_MODELS = [OPENAI_MODEL, CLAUDE_MODEL]


class _AnthropicStream:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    @property
    def text_stream(self):
        async def generate():
            yield "hi"
        return generate()

    async def get_final_message(self):
        return Message.model_construct(id="msg_1", type="message", role="assistant", content=[], model=CLAUDE_MODEL,
            stop_reason="end_turn", stop_sequence=None,
            usage=Usage.model_construct(input_tokens=5, output_tokens=1, cache_creation_input_tokens=0,
                                        cache_read_input_tokens=0))


@pytest.fixture
def built(monkeypatch):
    """The ``(sdk, api_key)`` of every SDK client constructed; the fakes answer one short text."""
    seen = []

    class FakeOpenAI:
        def __init__(self, api_key=None, **_options):
            seen.append(("openai", api_key))
            self.responses = NS(create=self._create)

        async def _create(self, **_request):
            async def events():
                yield ResponseTextDeltaEvent.model_construct(type="response.output_text.delta", delta="hi")
                yield ResponseCompletedEvent.model_construct(type="response.completed",
                    response=Response.model_construct(usage=ResponseUsage.model_construct(
                        input_tokens=5, output_tokens=1, input_tokens_details=None), output=[]))
            return events()

    class FakeAnthropic:
        def __init__(self, api_key=None, **_options):
            seen.append(("anthropic", api_key))
            self.messages = NS(stream=lambda **_request: _AnthropicStream())
    monkeypatch.setattr("openai.AsyncOpenAI", FakeOpenAI)
    monkeypatch.setattr("anthropic.AsyncAnthropic", FakeAnthropic)
    return seen


@pytest.fixture(autouse=True)
def _quiet_turns(monkeypatch):
    monkeypatch.setattr(turns, "build_system_prompt", lambda _chat: "system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda _chat: [])


@pytest.fixture
def user():
    return get_user_model().objects.create_user(username="credential-user", password="secret")


def _install(release, settings, *, models, openai_account=ACCOUNTS["openai"], **options):
    """A release whose openai models run on ``openai_account``; the second account has its own key setting."""
    state = release(models=models, providers={"openai": openai_account, "claude": ACCOUNTS["claude"]}, **options)
    settings.DCM_AI_POLICY_SOURCES = {**settings.DCM_AI_POLICY_SOURCES,
                                      SECOND_ACCOUNT: {"credential_setting": "OPENAI_API_KEY_SECOND"}}
    settings.OPENAI_API_KEY_SECOND = SECOND_KEY
    return state


def _complete(user, **options):
    return async_to_sync(completion.acomplete)(user, prompt="hello", **options)


def _chat(user, model=OPENAI_MODEL):
    driver = "openai_api" if model == OPENAI_MODEL else "anthropic_api"
    return AssistantChat.objects.create(owner=user, selected_driver=driver, selected_model=model,
                                        selected_effort="medium")


def _turn(chat, user):
    async def emit(_frame):
        pass
    return async_to_sync(turns.run_turn)(chat, user, "question", emit)


@pytest.mark.parametrize("model,sdk,key,account", [
    (OPENAI_MODEL, "openai", OPENAI_KEY, ACCOUNTS["openai"]),
    (CLAUDE_MODEL, "anthropic", CLAUDE_KEY, ACCOUNTS["claude"])])
def test_each_family_uses_the_key_of_its_own_account(model, sdk, key, account, user, release, settings, built):
    _install(release, settings, models=BOTH_MODELS)
    assert _complete(user, model=model).text == "hi"
    assert built == [(sdk, key)]
    turn = _turn(_chat(user, model), user)
    assert built == [(sdk, key), (sdk, key)] and (turn.model, turn.source_id) == (model, account)


def test_a_changed_account_changes_the_key_of_the_next_completion(user, release, settings, built):
    _install(release, settings, models=[OPENAI_MODEL])
    _complete(user, model=OPENAI_MODEL)
    _install(release, settings, models=[OPENAI_MODEL], openai_account=SECOND_ACCOUNT)
    _complete(user, model=OPENAI_MODEL)
    _install(release, settings, models=[OPENAI_MODEL])
    _complete(user, model=OPENAI_MODEL)
    assert built == [("openai", OPENAI_KEY), ("openai", SECOND_KEY), ("openai", OPENAI_KEY)]


def test_a_changed_account_changes_the_key_of_the_next_turn(user, release, settings, built):
    chat = _chat(user)
    _install(release, settings, models=[OPENAI_MODEL])
    _turn(chat, user)
    _install(release, settings, models=[OPENAI_MODEL], openai_account=SECOND_ACCOUNT)
    _turn(chat, user)
    assert built == [("openai", OPENAI_KEY), ("openai", SECOND_KEY)]
    turns_made = AssistantTurn.objects.filter(chat=chat).order_by("sequence")
    assert [row.source_id for row in turns_made] == [ACCOUNTS["openai"], SECOND_ACCOUNT]
    assert [row.state for row in turns_made] == ["completed", "completed"]


def _drop_account(settings):
    settings.DCM_AI_POLICY_SOURCES = {name: row for name, row in settings.DCM_AI_POLICY_SOURCES.items()
                                      if name != ACCOUNTS["openai"]}


BREAKS = {
    "empty-key": lambda settings: setattr(settings, "OPENAI_API_KEY", ""),
    "no-key": lambda settings: setattr(settings, "OPENAI_API_KEY", None),
    "unknown-setting": lambda settings: setattr(settings, "DCM_AI_POLICY_SOURCES", {
        **settings.DCM_AI_POLICY_SOURCES, ACCOUNTS["openai"]: {"credential_setting": "NO_SUCH_KEY_SETTING"}}),
    "unmapped-account": _drop_account,
}


@pytest.mark.parametrize("how", list(BREAKS))
def test_a_missing_or_unknown_credential_is_refused_before_any_client_is_built(how, user, release, settings, built):
    _install(release, settings, models=[OPENAI_MODEL])
    BREAKS[how](settings)
    with pytest.raises(ValueError, match="^invalid_selection$"):
        model_choice.resolve(user, OPENAI_MODEL)
    with pytest.raises(ValueError, match="^unavailable$"):
        model_choice.resolve(user)
    assert model_choice.released_models(user) == []
    for options, code in (({"model": OPENAI_MODEL}, "invalid_selection"), ({}, "unavailable")):
        with pytest.raises(DriverError) as error:
            _complete(user, **options)
        assert error.value.code == code
    chat = _chat(user)
    with pytest.raises(DriverError) as error:
        _turn(chat, user)
    assert error.value.code == "unavailable" and not AssistantTurn.objects.filter(chat=chat).exists()
    assert built == []


def test_the_default_model_falls_back_only_to_a_model_whose_own_account_has_a_key(user, release, settings, built):
    _install(release, settings, models=BOTH_MODELS, default=OPENAI_MODEL)
    assert model_choice.resolve(user).model == OPENAI_MODEL
    settings.OPENAI_API_KEY = ""
    fallback = model_choice.resolve(user)
    assert (fallback.model, fallback.driver, fallback.source_id, fallback.credential) == (
        CLAUDE_MODEL, "anthropic_api", ACCOUNTS["claude"], CLAUDE_KEY)
    assert [row["id"] for row in model_choice.released_models(user)] == [CLAUDE_MODEL]
    with pytest.raises(ValueError, match="^invalid_selection$"):
        model_choice.resolve(user, OPENAI_MODEL)
    assert _complete(user).text == "hi" and built == [("anthropic", CLAUDE_KEY)]
    settings.ANTHROPIC_API_KEY = ""
    with pytest.raises(ValueError, match="^unavailable$"):
        model_choice.resolve(user)


def test_the_key_of_the_named_account_counts_not_the_key_of_another_account_of_the_family(
        user, release, settings, built):
    _install(release, settings, models=BOTH_MODELS, default=OPENAI_MODEL, openai_account=SECOND_ACCOUNT)
    assert model_choice.resolve(user).credential == SECOND_KEY
    settings.OPENAI_API_KEY_SECOND = ""  # the first account still has its key, but the state names the second
    assert model_choice.resolve(user).model == CLAUDE_MODEL
    with pytest.raises(ValueError, match="^invalid_selection$"):
        model_choice.resolve(user, OPENAI_MODEL)
    _complete(user)
    assert built == [("anthropic", CLAUDE_KEY)]


def test_a_turn_on_a_model_that_lost_its_key_runs_on_the_default_model_of_a_keyed_account(
        user, release, settings, built):
    _install(release, settings, models=BOTH_MODELS, default=OPENAI_MODEL)
    settings.OPENAI_API_KEY = ""
    turn = _turn(_chat(user, OPENAI_MODEL), user)
    assert (turn.state, turn.model, turn.source_id) == ("completed", CLAUDE_MODEL, ACCOUNTS["claude"])
    assert built == [("anthropic", CLAUDE_KEY)]
