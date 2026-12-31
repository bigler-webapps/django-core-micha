import copy
import json
from types import SimpleNamespace as Namespace

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant import completion, disclosure, masking, turns
from django_core_micha.assistant.disclosure import DisclosureSession, ProtectedCategory, ProtectedPayload
from django_core_micha.assistant.drivers import anthropic_api, claude_cli, openai_api
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import AfterTurnResult, ToolSpec
from django_core_micha.assistant.models import AssistantChat

from .release_support import CLAUDE_MODEL, OPENAI_MODEL, install_release
from .subscription_support import declare_standard

SYNTHETIC_BIRTH_DATE = "31 April, fictional year 9999"
SYNTHETIC_ACCOUNT = "fictional account number Z9"


class AnthropicStream:
    def __init__(self, use_tool):
        self.use_tool = use_tool

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    @property
    async def text_stream(self):
        for part in ("Synthetic ", "answer"):
            yield part

    async def get_final_message(self):
        blocks = [{"type": "tool_use", "id": "call", "name": "lookup", "input": {}}] if self.use_tool else []
        return Namespace(content=blocks, usage=Namespace(input_tokens=11, output_tokens=3))


class CapturingProvider:
    def __init__(self, failure=None, *, use_tool=True):
        self.requests = []
        self.sdk_options = []
        self.failure = failure
        self.use_tool = use_tool
        self.messages = Namespace(stream=self.anthropic)
        self.responses = Namespace(create=self.openai)

    def with_options(self, **kwargs):
        self.sdk_options.append(kwargs)
        return self

    def capture(self, request):
        self.requests.append(copy.deepcopy(request))
        if self.failure:
            raise self.failure
        return self.use_tool and len(self.requests) == 1

    def anthropic(self, **request):
        return AnthropicStream(self.capture(request))

    async def openai(self, **request):
        use_tool = self.capture(request)

        async def events():
            yield Namespace(type="response.output_text.delta", delta="Synthetic answer")
            if use_tool:
                yield Namespace(type="response.output_item.added", item=Namespace(type="function_call",
                    id="item", call_id="call", name="lookup", arguments="{}"))
            yield Namespace(type="response.completed", response=Namespace(
                usage=Namespace(input_tokens=11, output_tokens=3), output=[]))

        return events()


MODEL_OF = {openai_api.OpenAIDriver: OPENAI_MODEL, anthropic_api.AnthropicDriver: CLAUDE_MODEL}
ROUTE_OF = {openai_api.OpenAIDriver: "openai_api", anthropic_api.AnthropicDriver: "anthropic_api"}


@pytest.fixture
def protected_setup(settings, monkeypatch, db):
    """Stored release (both models priced, generous caps) plus the protected-category hooks and a declared
    Standard masking capability; the drivers use the real guard, so a test of a real driver sees real
    reservation rows for the users it creates."""
    state = {"revision": 5, "release_allowed": True}
    install_release(settings, models=[OPENAI_MODEL, CLAUDE_MODEL], app_id="synthetic")
    declare_standard(settings)
    # Standard masking masks the selected fields only: both fields the tests disclose are selected here.
    category = ProtectedCategory("baseline", {("date",): "birth_date", ("bank_account_number",): "bank_account_number"})
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": category}
    settings.DCM_ASSISTANT_PROTECTED_RELEASE_CHECK = lambda *_: state["release_allowed"]
    monkeypatch.setattr(disclosure, "_profile", lambda _: (category, MaskingProfile(
        "baseline", state["revision"], 1, {"birth_date": False, "bank_account_number": False}, False)))
    return state


@pytest.mark.parametrize("driver_type", [openai_api.OpenAIDriver, anthropic_api.AnthropicDriver])
@pytest.mark.parametrize("change", [None, "revoked", "revised", "tool_only"])
def test_protects_initial_native_body_and_tool_continuation(driver_type, change, protected_setup):
    user = get_user_model().objects.create_user(username="protected-native")
    chat = Namespace(pk=202)
    session = DisclosureSession(user, chat, workload="chat", route=ROUTE_OF[driver_type])
    original = ProtectedPayload("test-source", "seed-release", "seed-version", {"date": SYNTHETIC_BIRTH_DATE})

    def tool_result(*_):
        if change == "revoked":
            protected_setup["release_allowed"] = False
        elif change == "revised":
            protected_setup["revision"] += 1
        return ProtectedPayload("test-source", "seed-release", "seed-version", {
            "bank_account_number": SYNTHETIC_ACCOUNT, "amount": 25}), [{"label": SYNTHETIC_ACCOUNT}]

    tool = ToolSpec("lookup", "Read records", "Read synthetic records", {}, tool_result)
    client = CapturingProvider()

    async def consume():
        prompt = "ordinary question" if change == "tool_only" else original
        return [event async for event in driver_type(client).stream(model=MODEL_OF[driver_type], user=user, chat=chat,
            disclosure=session, messages=[{"role": "user", "content": prompt}], tools=[tool])]

    if change in {"revoked", "revised"}:
        with pytest.raises(DriverError, match="protected_content_unavailable"):
            async_to_sync(consume)()
        assert len(client.requests) == 1
    else:
        events = async_to_sync(consume)()
        assert len(client.requests) == 2
        assert list(AIGuardReservation.objects.values_list("status", flat=True)) == ["settled", "settled"]
        assert any(event["type"] == "usage" for event in events)
        assert SYNTHETIC_ACCOUNT not in str(events)
        continuation = client.requests[-1]
        if driver_type is openai_api.OpenAIDriver:
            tool_text = next(row["output"] for row in continuation["input"] if row.get("type") == "function_call_output")
        else:
            tool_text = continuation["messages"][-1]["content"][0]["content"]
        assert json.loads(tool_text) == {"bank_account_number": "[MASKED]", "amount": 25}
    assert client.sdk_options == [{"max_retries": 0}] * (len(client.requests) - (change == "tool_only"))
    first = client.requests[0]
    first_messages = first["input"] if driver_type is openai_api.OpenAIDriver else first["messages"]
    if change == "tool_only":
        assert first_messages[0]["content"] == "ordinary question" and session.active
    else:
        assert json.loads(first_messages[0]["content"]) == {"date": "[MASKED]"}
    bodies = json.dumps(client.requests)
    assert "[MASKED]" in bodies
    for unknown_to_provider in (SYNTHETIC_ACCOUNT, SYNTHETIC_BIRTH_DATE, "seed-release", "seed-version"):
        assert unknown_to_provider not in bodies


@pytest.mark.parametrize("driver_type", [openai_api.OpenAIDriver, anthropic_api.AnthropicDriver])
def test_protected_provider_error_never_logs_body(driver_type, protected_setup, caplog, monkeypatch):
    class ProviderFailure(Exception):
        status_code = 400
        body = {"message": SYNTHETIC_ACCOUNT}

    user = get_user_model().objects.create_user(username="protected-error")
    client = CapturingProvider(ProviderFailure(SYNTHETIC_ACCOUNT))
    protected = ProtectedPayload("test-source", "release", 1, {"bank_account_number": SYNTHETIC_ACCOUNT})

    async def consume():
        async for _ in driver_type(client).stream(model=MODEL_OF[driver_type], user=user,
                messages=[{"role": "user", "content": protected}]):
            pass

    with pytest.raises(DriverError, match="provider_error") as failure:
        async_to_sync(consume)()
    assert failure.value.__cause__ is None
    # A definitive provider rejection releases the reservation: nothing is charged.
    assert list(AIGuardReservation.objects.values_list("status", flat=True)) == ["released"]
    assert (f"Protected assistant provider failed driver={ROUTE_OF[driver_type]} status=400 error=ProviderFailure"
            in caplog.messages)
    assert SYNTHETIC_ACCOUNT not in str(client.requests)

    monkeypatch.setattr(completion, "_make_driver", lambda *_: driver_type(client))
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(completion.acomplete)(user, prompt=protected, model=MODEL_OF[driver_type])
    assert len(client.requests) == 2
    assert caplog.messages.count(
        f"Protected assistant provider failed driver={ROUTE_OF[driver_type]} status=400 error=ProviderFailure") == 2
    assert SYNTHETIC_ACCOUNT not in caplog.text


@pytest.mark.asyncio
async def test_cli_refuses_wrapped_prompt_before_launch(monkeypatch):
    def invalid_process_lookup(*_):
        pytest.fail("CLI launch was attempted")

    monkeypatch.setattr(claude_cli.shutil, "which", invalid_process_lookup)
    protected = ProtectedPayload("test-source", "release", 1, SYNTHETIC_BIRTH_DATE)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async for _ in claude_cli.ClaudeCliDriver().stream(prompt=protected):
            pass


@pytest.mark.django_db
@pytest.mark.parametrize("driver_name,driver_type", [
    ("openai_api", openai_api.OpenAIDriver), ("anthropic_api", anthropic_api.AnthropicDriver),
])
@pytest.mark.parametrize("followup", ["allowed", "revoked", "revised", "worker_down", "worker_malformed"])
def test_chat_bodies_are_protected_on_repair_and_replay(driver_name, driver_type, followup,
        protected_setup, settings, monkeypatch):
    user = get_user_model().objects.create_user(username="protected-capture")
    chat = AssistantChat.objects.create(owner=user, selected_driver=driver_name,
                                       selected_model=MODEL_OF[driver_type], selected_effort="low")
    client = CapturingProvider(use_tool=False)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: driver_type(client))
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [])
    source = ProtectedPayload("test-source", "seed-release", "seed-version", {"date": SYNTHETIC_BIRTH_DATE})
    monkeypatch.setattr(turns, "build_turn_context", lambda *_, **__: source)
    after_calls = []

    def repair_once(*_):
        after_calls.append(True)
        if len(after_calls) == 1:
            return AfterTurnResult(repair=f"Review {SYNTHETIC_BIRTH_DATE} and {SYNTHETIC_ACCOUNT}")

    monkeypatch.setattr(turns, "process_after_turn", repair_once)

    async def emit(_):
        pass

    async_to_sync(turns.run_turn)(chat, user, "synthetic question", emit)
    assert len(client.requests) == 2
    assert "Please correct your previous answer" in str(client.requests[-1])
    assert '[MASKED]' in str(client.requests[-1])

    monkeypatch.setattr(turns, "build_turn_context", lambda *_, **__: None)
    if followup == "revoked":
        protected_setup["release_allowed"] = False
    elif followup == "revised":
        protected_setup["revision"] += 1
    elif followup.startswith("worker_"):
        category = ProtectedCategory("context", {(): "free_text"})
        monkeypatch.setattr(disclosure, "_profile", lambda _: (category,
            MaskingProfile("context", 6, 1, {"person_name": False}, True)))
        monkeypatch.setattr(turns, "build_turn_context", lambda *_, **__:
            ProtectedPayload("test-source", "seed-release", "seed-version", "Synthetic name here"))

        async def detection_failure(*_):
            if followup == "worker_down":
                raise TimeoutError("synthetic private detector failure")
            return {"schema": 1, "spans": [{"start": 0, "end": 100, "type": "person_name"}]}

        monkeypatch.setattr(masking.MaskingDetector, "detect", detection_failure)

    if followup in {"allowed", "revoked"}:
        async_to_sync(turns.run_turn)(chat, user, "safe follow-up", emit)
        assert len(client.requests) == 3
        assert "Synthetic answer" in str(client.requests[-1])
    else:
        with pytest.raises(DriverError, match="protected_content_unavailable"):
            async_to_sync(turns.run_turn)(chat, user, "safe follow-up", emit)
        assert len(client.requests) == 2
    for value in (SYNTHETIC_BIRTH_DATE, SYNTHETIC_ACCOUNT, "Synthetic name here", "seed-release"):
        assert value not in str(client.requests)
