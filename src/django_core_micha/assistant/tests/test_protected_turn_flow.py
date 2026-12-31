from dataclasses import asdict
from types import SimpleNamespace

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.assistant import completion, turns
from django_core_micha.assistant.disclosure import ProtectedCategory, ProtectedPayload, Release
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.drivers.openai_api import OpenAIDriver
from django_core_micha.assistant.hooks import AfterTurnResult, ToolSpec
from django_core_micha.assistant.models import AssistantChat
from django_core_micha.ai_policy.tests.ai_config_support import caps as group_caps

from .release_support import OPENAI_MODEL, install_release
from .test_turn_guard_bracketing import Client

pytestmark = pytest.mark.django_db
RECEIPT = Release("person", "release", "v1", "context", 1, 1)
TOKEN = "[NAME_" + "a" * 32 + "]"


class Session:
    valid = True
    def __init__(self, user, chat=None, *, workload=None, route=None):
        self.releases = []
        self.names = []
        self.workload, self.route = workload, route
    def mode(self):
        return "standard"
    @property
    def active(self):
        return bool(self.releases)
    async def prepare(self, value):
        if isinstance(value, ProtectedPayload):
            self.releases.append(RECEIPT)
            self.names.append((RECEIPT, {TOKEN: "Alice Example"}))
            return TOKEN
        return value
    def add_replay(self, records, *, inherited=False):
        self.releases.extend(records)
    def add_profile_only(self, records):
        pass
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
def setup(monkeypatch, settings, db):
    from django_core_micha.assistant import disclosure
    install_release(settings, models=[OPENAI_MODEL])
    monkeypatch.setattr(disclosure, "DisclosureSession", Session)
    monkeypatch.setattr(turns, "build_system_prompt", lambda *a: "system")
    monkeypatch.setattr(turns, "tools_for_chat", lambda *a: [])
    user = get_user_model().objects.create_user(username="protected-flow")
    chat = AssistantChat.objects.create(owner=user, selected_driver="openai_api", selected_model=OPENAI_MODEL,
                                        selected_effort="low")
    return user, chat


@override_settings(DCM_ASSISTANT_PROTECTED_CATEGORIES={"person": object()})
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


def test_one_shot_masks_before_serialization(setup, monkeypatch):
    user, _ = setup
    driver = Driver()
    monkeypatch.setattr(completion, "_make_driver", lambda *a: driver)
    result = async_to_sync(completion.acomplete)(user, prompt=ProtectedPayload("person", "release", "v1", "Alice Example"), model=OPENAI_MODEL, effort="low")
    assert result.text == TOKEN
    assert "Alice Example" not in str(driver.calls[0]["messages"])
    assert driver.calls[0]["disclosure"].active


def test_protected_one_shot_repair_excludes_previous_answer(setup, monkeypatch):
    user, _ = setup
    calls = []

    class StructuredDriver:
        async def stream(self, **kwargs):
            calls.append(kwargs)
            text = '{"synthetic private key":"fictional identifier"}' if len(calls) == 1 else '{"count":2}'
            yield {"type": "delta", "text": text}

    monkeypatch.setattr(completion, "_make_driver", lambda *_: StructuredDriver())
    schema = {"type": "object", "properties": {"count": {"type": "integer"}},
              "required": ["count"], "additionalProperties": False}
    result = async_to_sync(completion.acomplete)(user, prompt=ProtectedPayload("person", "release", "v1", "Alice Example"),
        model=OPENAI_MODEL, effort="low", response_schema=schema)
    assert result.data == {"count": 2} and len(calls) == 2
    assert "fictional identifier" not in str(calls[1]["messages"])
    assert "synthetic private key" not in str(calls[1]["messages"])
    assert TOKEN in calls[1]["messages"][0]["content"]


def test_split_provider_token_restores_only_at_delivery(setup, monkeypatch, settings):
    user, chat = setup
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"person": ProtectedCategory("context", {(): "free_text"})}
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


DETAIL = "Alice Example as quoted by the provider"
REFUSED = "protected_content_unavailable"
# A failed protected call: (what the provider request raises, the code the caller gets).
FAILURES = [*(pytest.param(DriverError(code, DETAIL), code, id=code) for code in (
                "not_served", "model_not_released", "monthly_cap_reached", "insufficient_tokens", "unpriced_route",
                "accounting_unavailable", "quota_exceeded", "project_owner_unavailable")),
            pytest.param(DriverError("provider_error", DETAIL), REFUSED, id="provider-error"),
            pytest.param(DriverError("invalid_output", DETAIL), REFUSED, id="unlisted-code"),
            pytest.param(DriverError("access_lost", DETAIL), REFUSED, id="access-lost-code"),
            pytest.param(RuntimeError(DETAIL), REFUSED, id="provider-exception")]


class Failing:
    def __init__(self, error, before=lambda: None):
        self.error, self.before = error, before

    async def stream(self, **kwargs):
        self.before()
        raise self.error
        yield


def _failing_protected_turn(setup, monkeypatch, driver, expected=DriverError):
    user, chat = setup
    monkeypatch.setattr(turns, "_make_driver", lambda *_: driver)
    monkeypatch.setattr(turns, "build_turn_context",
                        lambda *_, **__: ProtectedPayload("person", "release", "v1", "Alice Example"))
    frames = []

    async def emit(frame):
        frames.append(frame)

    with pytest.raises(expected) as caught:
        async_to_sync(turns.run_turn)(chat, user, "question", emit)
    return caught.value, chat.turns.get(), frames


# A turn treats the ``access_lost`` code as a lost access (below), so that case is for completions only.
@pytest.mark.parametrize("error,code", [case for case in FAILURES if case.id != "access-lost-code"])
def test_a_failed_protected_turn_reports_only_refusal_reasons(setup, monkeypatch, error, code):
    raised, row, frames = _failing_protected_turn(setup, monkeypatch, Failing(error))
    assert (raised.code, str(raised)) == (code, code)
    assert (row.state, row.error_code, row.assistant_text, row.tool_trace) == ("failed", code, "", [])
    assert frames[-1]["type"] == "turn" and frames[-1]["turn"]["error_code"] == code
    assert DETAIL not in str(frames)


def test_a_lost_access_is_not_replaced_by_a_refusal_reason(setup, monkeypatch, settings):
    valid = [True]
    settings.DCM_ASSISTANT_TURN_VALIDITY = lambda *_: valid[0]
    driver = Failing(DriverError("monthly_cap_reached", DETAIL), before=lambda: valid.__setitem__(0, False))
    raised, row, _frames = _failing_protected_turn(setup, monkeypatch, driver, turns.AccessLost)
    assert raised.code == "access_lost"
    assert (row.state, row.error_code, row.assistant_text) == ("cancelled", REFUSED, "")


@pytest.mark.parametrize("error,code", FAILURES)
def test_a_failed_protected_completion_reports_only_refusal_reasons(setup, monkeypatch, error, code):
    user, _ = setup
    monkeypatch.setattr(completion, "_make_driver", lambda *_: Failing(error))
    with pytest.raises(DriverError) as caught:
        async_to_sync(completion.acomplete)(user, prompt=ProtectedPayload("person", "release", "v1", "Alice Example"),
                                            model=OPENAI_MODEL, effort="low")
    assert (caught.value.code, str(caught.value), caught.value.__cause__) == (code, code, None)


def test_a_real_guard_refusal_reaches_a_protected_completion_and_turn(setup, monkeypatch, settings):
    user, _ = setup
    install_release(settings, models=[OPENAI_MODEL], caps=group_caps(0, 0, 0))
    client = Client()
    monkeypatch.setattr(completion, "_make_driver", lambda *_: OpenAIDriver(client))
    with pytest.raises(DriverError) as caught:
        async_to_sync(completion.acomplete)(user, prompt=ProtectedPayload("person", "release", "v1", "Alice Example"),
                                            model=OPENAI_MODEL, effort="low")
    assert caught.value.code == "monthly_cap_reached"

    raised, row, frames = _failing_protected_turn(setup, monkeypatch, OpenAIDriver(client))
    assert raised.code == "monthly_cap_reached"
    assert (row.state, row.error_code, row.assistant_text) == ("failed", "monthly_cap_reached", "")
    assert frames[-1]["type"] == "turn" and frames[-1]["turn"]["error_code"] == "monthly_cap_reached"
    assert client.requests == [] and not AIGuardReservation.objects.exists()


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
