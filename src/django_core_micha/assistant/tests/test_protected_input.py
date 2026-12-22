import json
from types import SimpleNamespace

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model

from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant import disclosure, turns
from django_core_micha.assistant.disclosure import ProtectedInputSpec, ProtectedPayload
from django_core_micha.assistant.drivers import anthropic_api, openai_api
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import AfterTurnResult, ToolSpec
from django_core_micha.assistant.models import AssistantChat, AssistantSummary, AssistantTurn
from django_core_micha.assistant.tests.test_protected_provider_disclosure import (
    MODEL_OF, CapturingProvider, protected_setup,
)

from .release_support import CLAUDE_MODEL, OPENAI_MODEL, install_release

pytestmark = pytest.mark.django_db
PRIVATE = "birthday: 01.02.2000"


@pytest.fixture
def chat_setup(settings, monkeypatch, protected_setup):
    # Standard masking: the message is masked only because its kind is selected here (the whole text is replaced).
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1", "birth_date")
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [])
    monkeypatch.setattr(turns, "build_turn_context", lambda *_, **__: None)
    user = get_user_model().objects.create_user(username="input-protection")
    chat = AssistantChat.objects.create(owner=user, selected_driver="openai_api", selected_model=OPENAI_MODEL,
                                        selected_effort="low")
    return user, chat


def use_route(chat, driver_type):
    """Point the chat at the released model of a paid route (the turn resolves the route from the model)."""
    route = "openai_api" if driver_type is openai_api.OpenAIDriver else "anthropic_api"
    chat.selected_driver, chat.selected_model = route, MODEL_OF[driver_type]
    chat.save(update_fields=["selected_driver", "selected_model"])


async def emit(frame):
    pass


@pytest.mark.parametrize("driver_type", [openai_api.OpenAIDriver, anthropic_api.AnthropicDriver])
@pytest.mark.parametrize("with_context", [False, True])
def test_request_repair_and_replay_mask_input(chat_setup, monkeypatch, driver_type, with_context):
    user, chat = chat_setup
    use_route(chat, driver_type)
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: driver_type(client))
    if with_context:
        monkeypatch.setattr(turns, "build_turn_context", lambda *_, **__: ProtectedPayload(
            "test-source", "context", "v1", {"date": "synthetic context"}))
    attempts = []
    monkeypatch.setattr(turns, "process_after_turn", lambda *_: attempts.append(1) or
                        (AfterTurnResult(repair=PRIVATE) if len(attempts) == 1 else None))
    row = async_to_sync(turns.run_turn)(chat, user, PRIVATE + " unique-first-turn booking date 2026-12-01", emit)
    row.refresh_from_db()
    assert PRIVATE in row.user_text and PRIVATE not in json.dumps(client.requests)
    assert "2026-12-01" not in json.dumps(client.requests)
    assert row.protected_input["text"] == "[MASKED]"
    async_to_sync(turns.run_turn)(chat, user, "follow-up " + PRIVATE, emit)
    assert len(client.requests) == 3
    assert PRIVATE not in json.dumps(client.requests)
    assert row.protected_input["text"] in json.dumps(client.requests[-1])
    assert "unique-first-turn" not in json.dumps(client.requests[-1])


@pytest.mark.parametrize("failure", ["legacy", "tamper", "summary", "revoked", "revised"])
def test_unverified_history_refuses_without_provider_call(chat_setup, monkeypatch, protected_setup, failure):
    user, chat = chat_setup
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    row = async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    if failure == "legacy":
        row.protected_input = None
        row.save(update_fields=["protected_input"])
    elif failure == "tamper":
        row.protected_input["text"] = PRIVATE
        row.save(update_fields=["protected_input"])
    elif failure == "summary":
        AssistantSummary.objects.create(chat=chat, up_to_sequence=row.sequence, text=PRIVATE)
    elif failure == "revoked":
        protected_setup["release_allowed"] = False
    else:
        protected_setup["revision"] += 1
    frames = []
    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, PRIVATE, collect)
    assert len(client.requests) == 1
    assert {"type": "notice", "code": "protected_history_unverified"} in frames
    assert PRIVATE not in str([frame for frame in frames if frame["type"] in ("error", "notice")])
    assert_no_usage(chat)


@pytest.mark.parametrize("failure", ["hook", "category", "profile", "missing_profile", "denied", "detector"])
def test_bad_protection_refuses_without_dispatch(chat_setup, settings, monkeypatch, protected_setup, failure, caplog):
    user, chat = chat_setup
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    if failure == "hook":
        settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: 1
    elif failure == "category":
        settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("unknown", "r", "v")
    elif failure == "profile":
        monkeypatch.setattr(disclosure, "_profile", lambda *_: (_ for _ in ()).throw(ValueError()))
    elif failure == "missing_profile":
        monkeypatch.setattr(disclosure, "_profile", lambda *_: (_ for _ in ()).throw(LookupError()))
    elif failure == "denied":
        protected_setup["release_allowed"] = False
    else:
        from django_core_micha.ai_policy.masking import MaskingProfile
        from django_core_micha.assistant import masking_detector
        # A free-text message needs the detector: its failure refuses the turn.
        settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1", "free_text")
        category = settings.DCM_ASSISTANT_PROTECTED_CATEGORIES["test-source"]
        monkeypatch.setattr(disclosure, "_profile", lambda *_: (category,
            MaskingProfile("baseline", 6, 1, {"person_name": True}, True)))
        async def fail(*_):
            raise ValueError(PRIVATE)
        monkeypatch.setattr(masking_detector.MaskingDetector, "detect", fail)
    frames = []
    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, PRIVATE, collect)
    assert client.requests == []
    assert PRIVATE not in str([frame for frame in frames if frame["type"] in ("error", "notice")]) + caplog.text
    assert_no_usage(chat)


def test_unsupported_route_refuses_before_dispatch(chat_setup, settings, monkeypatch):
    # The subscription route (open to a superuser while the state's switch is on) takes no protected input
    # unless the app declares it ready for that route; the capability of this fixture covers the paid routes only.
    user, chat = chat_setup
    install_release(settings, models=[OPENAI_MODEL, CLAUDE_MODEL], operator_subscription=True, app_id="synthetic")
    type(user).objects.filter(pk=user.pk).update(is_superuser=True)
    user.is_superuser = True
    chat.selected_driver, chat.selected_model = "claude_cli", CLAUDE_MODEL
    chat.save(update_fields=["selected_driver", "selected_model"])
    monkeypatch.setattr(turns, "_make_driver", lambda *_: pytest.fail("provider dispatched"))
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    assert_no_usage(chat)


def test_revocation_before_repair_stops_next_request(chat_setup, monkeypatch, protected_setup):
    user, chat = chat_setup
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    def repair(*_):
        protected_setup["release_allowed"] = False
        return AfterTurnResult(repair=PRIVATE)
    monkeypatch.setattr(turns, "process_after_turn", repair)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    assert len(client.requests) == 1
    assert PRIVATE not in str(client.requests)


def test_repair_excludes_raw_failed_provider_output(chat_setup, monkeypatch):
    user, chat = chat_setup
    client = CapturingProvider(use_tool=False)
    async def create(**request):
        client.capture(request)
        async def events():
            yield SimpleNamespace(type="response.output_text.delta", delta=PRIVATE)
            yield SimpleNamespace(type="response.completed", response=SimpleNamespace(
                usage=SimpleNamespace(input_tokens=1, output_tokens=1), output=[]))
        return events()
    client.responses.create = create
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    calls = []
    monkeypatch.setattr(turns, "process_after_turn", lambda *_: calls.append(1) or
                        (AfterTurnResult(repair=PRIVATE) if len(calls) == 1 else None))
    async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    assert len(client.requests) == 2
    assert PRIVATE not in str(client.requests[1])


def test_ordinary_chat_retains_input(chat_setup, settings, monkeypatch):
    user, chat = chat_setup
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    row = async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    assert PRIVATE in str(client.requests)
    assert row.protected_input is None


@pytest.mark.parametrize("driver_type", [openai_api.OpenAIDriver, anthropic_api.AnthropicDriver])
def test_tool_continuation_keeps_input_masked(chat_setup, settings, monkeypatch, driver_type):
    user, chat = chat_setup
    use_route(chat, driver_type)
    client = CapturingProvider(use_tool=True)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: driver_type(client))
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec(
        "lookup", "Lookup", "Lookup", {}, lambda *_: ("safe result", []))])
    async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    assert len(client.requests) == 2
    assert PRIVATE not in str(client.requests)
    assert "[MASKED]" in str(client.requests)


def assert_no_usage(chat):
    from django.apps import apps
    row = AssistantTurn.objects.filter(chat=chat).order_by("-sequence").first()
    assert not row.provider_started and not row.usage_reported
    assert all(value == 0 for value in row.usage.values())
    # No request of this turn reached the provider: none of its guard reservations was settled.
    assert not AIGuardReservation.objects.filter(reference__startswith=f"chat-turn:{row.pk}:", status="settled").exists()
    if apps.is_installed("django_core_micha.billing"):
        from django_core_micha.billing.models import AICostRecord
        assert not AICostRecord.objects.filter(purpose="chat", reference__startswith=f"chat-turn:{row.pk}:").exists()


def test_hook_disabled_after_protected_turn_refuses_history(chat_setup, settings, monkeypatch, caplog):
    user, chat = chat_setup
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    async_to_sync(turns.run_turn)(chat, user, PRIVATE + " first", emit)
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    frames = []
    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match="protected_content_unavailable") as error:
        async_to_sync(turns.run_turn)(chat, user, PRIVATE + " second", collect)
    assert len(client.requests) == 1
    assert {"type": "notice", "code": "protected_history_unverified"} in frames
    errors = [frame for frame in frames if frame["type"] in ("error", "notice")]
    assert PRIVATE not in str(client.requests) + str(error.value) + str(errors) + caplog.text
    assert_no_usage(chat)


@pytest.mark.parametrize("driver_type", [openai_api.OpenAIDriver, anthropic_api.AnthropicDriver])
def test_revocation_before_tool_continuation(chat_setup, settings, monkeypatch, protected_setup, driver_type, caplog):
    user, chat = chat_setup
    use_route(chat, driver_type)
    client = CapturingProvider(use_tool=True)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: driver_type(client))
    def revoke(*_):
        protected_setup["release_allowed"] = False
        return "safe", []
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec("lookup", "Lookup", "Lookup", {}, revoke)])
    frames = []
    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match="protected_content_unavailable") as error:
        async_to_sync(turns.run_turn)(chat, user, PRIVATE, collect)
    assert len(client.requests) == 1
    errors = [frame for frame in frames if frame["type"] in ("error", "notice")]
    assert PRIVATE not in str(client.requests) + str(error.value) + str(errors) + caplog.text


@pytest.mark.parametrize("tamper", ["other_turn", "other_chat", "release"])
def test_provenance_binding_refuses_replay(chat_setup, monkeypatch, tamper):
    user, chat = chat_setup
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    first = async_to_sync(turns.run_turn)(chat, user, PRIVATE + " first", emit)
    if tamper == "other_turn":
        target = async_to_sync(turns.run_turn)(chat, user, PRIVATE + " second", emit)
        target.protected_input, target.protected_replay = first.protected_input, first.protected_replay
    elif tamper == "other_chat":
        other = AssistantChat.objects.create(owner=user, selected_driver="openai_api", selected_model=OPENAI_MODEL, selected_effort="low")
        target = async_to_sync(turns.run_turn)(other, user, PRIVATE + " other", emit)
        target.protected_input, target.protected_replay = first.protected_input, first.protected_replay
        chat = other
    else:
        target = first
        target.protected_input["release"]["source_version"] = "modified"
        target.protected_replay = [target.protected_input["release"]]
    target.save(update_fields=["protected_input", "protected_replay"])
    before = len(client.requests)
    frames = []
    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, PRIVATE + " follow-up", collect)
    assert len(client.requests) == before
    assert {"type": "notice", "code": "protected_history_unverified"} in frames
    assert PRIVATE not in str(client.requests) + str([frame for frame in frames if frame["type"] in ("error", "notice")])
    assert_no_usage(chat)


def test_protected_input_names_display_replay_and_one_shot(chat_setup, settings, monkeypatch):
    from django_core_micha.assistant import completion
    from django_core_micha.assistant.disclosure import ProtectedCategory
    from django_core_micha.assistant.tests.test_protected_turn_flow import Driver, Session, TOKEN
    user, chat = chat_setup
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"person": ProtectedCategory("context", {(): "free_text"})}
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("person", "release", "v1", "free_text")
    monkeypatch.setattr(disclosure, "DisclosureSession", Session)
    monkeypatch.setattr("django_core_micha.ai_policy.masking.get_masking_profile", lambda _:
        SimpleNamespace(id="context", revision=1, version=1, types={"person_name": True}))
    monkeypatch.setattr("django_core_micha.assistant.protected_delivery.release_allowed", lambda *_: True)
    driver = Driver()
    monkeypatch.setattr(turns, "_make_driver", lambda *_: driver)
    monkeypatch.setattr(completion, "_make_driver", lambda *_: driver)
    row = async_to_sync(turns.run_turn)(chat, user, "Alice Example", emit)
    assert row.protected_names and row.protected_input["text"] == TOKEN
    assert turns.turn_payload(row, chat, viewer=user)["assistant_text"] == "Alice Example"
    following = async_to_sync(turns.run_turn)(chat, user, "follow-up", emit)
    assert TOKEN in str(driver.calls[1]["messages"])
    assert following.protected_names
    assert turns.turn_payload(following, chat, viewer=user)["assistant_text"] == "Alice Example"
    result = async_to_sync(completion.acomplete)(user, prompt=ProtectedPayload("person", "release", "v1", "Alice Example"),
        model=OPENAI_MODEL, effort="low")
    assert result.text == TOKEN
    assert "Alice Example" not in str(driver.calls[-1]["messages"])
