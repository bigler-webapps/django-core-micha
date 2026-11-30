from dataclasses import asdict
from types import SimpleNamespace

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

from django_core_micha.assistant import completion, turns
from django_core_micha.assistant.disclosure import ProtectedCategory, ProtectedPayload, Release
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import AfterTurnResult, ToolSpec
from django_core_micha.assistant.models import AssistantChat

pytestmark = pytest.mark.django_db
RECEIPT = Release("person", "release", "v1", "context", 1, 1)
TOKEN = "[NAME_" + "a" * 32 + "]"


class Session:
    valid = True
    def __init__(self, user, chat=None):
        self.releases = []
        self.names = []
    @property
    def active(self):
        return bool(self.releases)
    async def prepare(self, value):
        if isinstance(value, ProtectedPayload):
            self.releases.append(RECEIPT)
            self.names.append((RECEIPT, {TOKEN: "Alice Example"}))
            return TOKEN
        return value
    def add_replay(self, records):
        self.releases.extend(records)
    def add_replay_names(self, names):
        self.names.extend(names)
    async def recheck(self):
        if self.releases and not self.valid:
            raise DriverError("protected_content_unavailable")


class Driver:
    def __init__(self): self.calls = []
    async def stream(self, **kwargs):
        self.calls.append(kwargs)
        session = kwargs.get("disclosure")
        if session: await session.recheck()
        yield {"type": "delta", "text": TOKEN[:8]}
        yield {"type": "delta", "text": TOKEN[8:]}


@pytest.fixture
def setup(monkeypatch, settings):
    from django_core_micha.assistant import disclosure
    settings.DCM_ASSISTANT_CATALOGUE = [{"driver": "openai_api", "model": "m", "efforts": ["low"],
                                        "billing": "pay_per_use", "default": True}]
    monkeypatch.setattr(disclosure, "DisclosureSession", Session)
    monkeypatch.setattr(turns, "resolve_credential", lambda *a: ("key", "deployment"))
    monkeypatch.setattr(turns, "build_system_prompt", lambda *a: "system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda *a: [])
    user = get_user_model().objects.create_user(username="protected-flow")
    chat = AssistantChat.objects.create(owner=user, selected_driver="openai_api", selected_model="m", selected_effort="low")
    return user, chat


@override_settings(DCM_ASSISTANT_CATALOGUE=[{"driver":"openai_api", "model":"m", "efforts":["low"], "billing":"pay_per_use", "default":True}], DCM_ASSISTANT_PROTECTED_CATEGORIES={"person": object()})
def test_context_repair_replay_and_revocation(setup, monkeypatch):
    user, chat = setup
    driver = Driver()
    monkeypatch.setattr(turns, "_make_driver", lambda *a: driver)
    monkeypatch.setattr(turns, "build_turn_context", lambda *a, **kw: ProtectedPayload("person", "release", "v1", "Alice Example"))
    attempts = []
    monkeypatch.setattr(turns, "process_after_turn", lambda *a: attempts.append(1) or (AfterTurnResult(repair="Check Alice Example, fictional account Z9 and birth 01.02.2000") if len(attempts) == 1 else None))
    frames = []
    async def emit(frame): frames.append(frame)
    row = async_to_sync(turns.run_turn)(chat, user, "question", emit)
    row.refresh_from_db()
    assert row.assistant_text == TOKEN and row.protected_replay == [asdict(RECEIPT)]
    assert "Alice Example" not in str(driver.calls[0]["messages"])
    assert driver.calls[1]["messages"][-1]["content"].endswith("Please correct your previous answer and try again.")
    assert "fictional account Z9" not in str(driver.calls) and "01.02.2000" not in str(driver.calls)
    assert callable(driver.calls[1]["authorize"])
    assert not any(frame["type"] == "delta" for frame in frames)
    monkeypatch.setattr(turns, "build_turn_context", lambda *a, **kw: None)
    Session.valid = False
    try:
        with pytest.raises(DriverError, match="protected_content_unavailable"):
            async_to_sync(turns.run_turn)(chat, user, "again", emit)
        assert len(driver.calls) == 2
    finally:
        Session.valid = True


@override_settings(DCM_ASSISTANT_CATALOGUE=[{"driver":"openai_api", "model":"m", "efforts":["low"], "billing":"pay_per_use", "default":True}])
def test_one_shot_masks_before_serialization(setup, monkeypatch):
    user, _ = setup
    driver = Driver()
    monkeypatch.setattr(completion, "_make_driver", lambda *a: driver)
    monkeypatch.setattr(completion, "resolve_credential", lambda *a: ("key", "deployment"))
    result = async_to_sync(completion.acomplete)(user, prompt=ProtectedPayload("person", "release", "v1", "Alice Example"), driver="openai_api", model="m", effort="low")
    assert result.text == TOKEN
    assert "Alice Example" not in str(driver.calls[0]["messages"])
    assert driver.calls[0]["disclosure"].active


@override_settings(DCM_ASSISTANT_CATALOGUE=[{"driver":"openai_api", "model":"m", "efforts":["low"], "billing":"pay_per_use", "default":True}])
def test_protected_one_shot_repair_excludes_previous_answer(setup, monkeypatch):
    user, _ = setup
    calls = []

    class StructuredDriver:
        async def stream(self, **kwargs):
            calls.append(kwargs)
            text = '{"synthetic private key":"fictional identifier"}' if len(calls) == 1 else '{"count":2}'
            yield {"type": "delta", "text": text}

    monkeypatch.setattr(completion, "_make_driver", lambda *_: StructuredDriver())
    monkeypatch.setattr(completion, "resolve_credential", lambda *a: ("key", "deployment"))
    schema = {"type": "object", "properties": {"count": {"type": "integer"}},
              "required": ["count"], "additionalProperties": False}
    result = async_to_sync(completion.acomplete)(user, prompt=ProtectedPayload("person", "release", "v1", "Alice Example"),
        driver="openai_api", model="m", effort="low", response_schema=schema)
    assert result.data == {"count": 2} and len(calls) == 2
    assert "fictional identifier" not in str(calls[1]["messages"])
    assert "synthetic private key" not in str(calls[1]["messages"])
    assert TOKEN in calls[1]["messages"][0]["content"]


def test_split_provider_token_restores_only_at_delivery(setup, monkeypatch, settings):
    user, chat = setup
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"person": ProtectedCategory("context")}
    monkeypatch.setattr(turns, "_make_driver", lambda *_: Driver())
    monkeypatch.setattr(turns, "build_turn_context", lambda *_, **__:
        ProtectedPayload("person", "release", "v1", "Alice Example"))
    monkeypatch.setattr("django_core_micha.ai_policy.masking.get_masking_profile", lambda _:
        SimpleNamespace(id="context", revision=1, version=1, types={"person_name": True}))
    monkeypatch.setattr("django_core_micha.assistant.protected_delivery.release_allowed", lambda *_: True)
    frames = []

    async def emit(frame):
        frames.append(frame)

    row = async_to_sync(turns.run_turn)(chat, user, "question", emit)
    assert row.assistant_text == TOKEN
    assert "Alice Example" not in str(frames)
    assert turns.turn_payload(row, chat, viewer=user)["assistant_text"] == "Alice Example"


def test_protected_turn_is_excluded_from_summary(setup, monkeypatch):
    from django_core_micha.assistant.models import AssistantTurn
    user, chat = setup
    AssistantTurn.objects.create(chat=chat, sequence=1, state="completed", user_text="q",
                                 assistant_text=TOKEN, protected_replay=[asdict(RECEIPT)])
    monkeypatch.setattr(turns, "_make_driver", lambda *args: pytest.fail("summary dispatched"))
    assert async_to_sync(turns._summarize_if_needed)(chat, user, "question") is None


def test_ordinary_tool_and_after_turn_stay_available_with_protected_categories(setup, monkeypatch, settings):
    user, chat = setup
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"person": object()}
    driver = Driver()
    tool = ToolSpec("ordinary", "Ordinary", "Ordinary result", {}, lambda *_: ("plain data", []))
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [tool])
    monkeypatch.setattr(turns, "_make_driver", lambda *_: driver)
    frame = {"name": "ordinary_update", "payload": {"seen": True}}
    monkeypatch.setattr(turns, "process_after_turn", lambda *_: AfterTurnResult(text="Display text", frames=[frame]))
    frames = []

    async def emit(value):
        frames.append(value)

    row = async_to_sync(turns.run_turn)(chat, user, "ordinary question", emit)
    assert row.protected_replay is None and row.assistant_text == "Display text"
    assert driver.calls[0]["tools"] == [tool]
    assert {"type": "app", **frame} in frames
    assert any(value["type"] == "delta" for value in frames)
