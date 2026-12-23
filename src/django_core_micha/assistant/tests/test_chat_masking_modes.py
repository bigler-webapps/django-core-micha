"""T2: chat masking is Standard only (selected fields), synthetic data only.

A workload that declares any other mode (the removed ``context`` mode included) is refused before the provider.
"""
import json

import pytest
from asgiref.sync import async_to_sync

from django_core_micha.ai_policy.masking import MaskingProfile
from django_core_micha.assistant import disclosure, turns
from django_core_micha.assistant.disclosure import (
    FieldSelection, ProtectedCategory, ProtectedInputSpec, ProtectedPayload,
)
from django_core_micha.assistant.drivers import openai_api
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import ToolSpec
from django_core_micha.assistant.masking_detector import MaskingDetector
from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
from django_core_micha.assistant.tests.masking_support import PRIVATE, selected  # noqa: F401
from django_core_micha.assistant.tests.test_protected_input import chat_setup, emit, protected_setup  # noqa: F401
from django_core_micha.assistant.tests.test_protected_provider_disclosure import CapturingProvider

from .release_support import OPENAI_MODEL

pytestmark = pytest.mark.django_db


def use_modes(settings, mode="standard", *, ready=True, workload="chat"):
    settings.DCM_AI_POLICY_APP_ID = "synthetic"
    settings.DCM_AI_POLICY_ENVIRONMENT = "test"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
        1, "synthetic", "test", {workload: WorkloadMasking(ready, mode)})


def spec(kind=None, **kwargs):
    return lambda *_: ProtectedInputSpec("test-source", "release", "v1", kind, **kwargs)


def context_payload(exclusions=None):
    value = {"selected": PRIVATE, "date": "synthetic date", "other": f"note {PRIVATE}"}
    return lambda *_, **__: {"raw": f"shell {PRIVATE}", "protected": ProtectedPayload(
        "test-source", "context", "v1", value, None, exclusions)}


def sent(client):
    return json.dumps(client.requests)


def test_standard_masks_the_selected_fields_and_keeps_the_rest(selected, settings, monkeypatch):
    (user, chat), client, calls = selected
    use_modes(settings, "standard")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date")
    monkeypatch.setattr(turns, "build_turn_context", context_payload())
    row = async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    assert row.protected_input["text"] == "[MASKED]"
    body = sent(client)
    assert "synthetic date" not in body
    # Standard never scans fields that no rule selects: the unselected note and the shell keep their text.
    assert f"note {PRIVATE}" in body.replace("\\", "") and f"shell {PRIVATE}" in body.replace("\\", "")
    assert [text for text, _ in calls] == [PRIVATE]


@pytest.mark.parametrize("kind", [None, "birth_date", "free_text"])
def test_message_context_and_replay(selected, settings, monkeypatch, kind):
    (user, chat), client, calls = selected
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1", kind)
    monkeypatch.setattr(turns, "build_turn_context", lambda *_, **__: {
        "raw": "Unrelated context", "protected": ProtectedPayload("test-source", "context", "v1",
            {"selected": PRIVATE, "date": "synthetic date", "other": "Unrelated context"})})
    row = async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    assert row.protected_input["selection"]
    expected = PRIVATE if kind is None else "[MASKED]"
    assert row.protected_input["text"] == expected
    body = json.dumps(client.requests)
    assert '"selected": "[MASKED]"' in body.replace('\\', '')
    assert "synthetic date" not in body and body.count(PRIVATE) == (1 if kind is None else 0)
    # The message and the context field are the same text: it is searched once.
    assert [text for text, _ in calls] == [PRIVATE]
    async_to_sync(turns.run_turn)(chat, user, "second", emit)
    history = [item for item in client.requests[-1]["input"] if item.get("role") == "user"]
    assert history[0]["content"] == expected
    if kind is not None:
        assert PRIVATE not in json.dumps(client.requests[-1])


@pytest.mark.parametrize("change", ["rules", "message_kind", "tamper", "revoked"])
def test_changed_or_unverified_history_refuses(selected, settings, protected_setup, change):  # noqa: F811
    (user, chat), client, _ = selected
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1", "birth_date")
    row = async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    if change == "rules":
        settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": ProtectedCategory("baseline", {})}
    elif change == "message_kind":
        settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1", None)
    elif change == "tamper":
        row.protected_input["selection"] = "0" * 64
        row.save(update_fields=["protected_input"])
    else:
        protected_setup["release_allowed"] = False
    frames = []

    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "follow-up", collect)
    assert len(client.requests) == 1
    assert {"type": "notice", "code": "protected_history_unverified"} in frames


@pytest.mark.parametrize("kind", ["ordinary", None, "birth_date", "free_text", "invalid_profile"])
def test_detector_outage_and_profile_fail_closed(selected, settings, monkeypatch, kind):
    (user, chat), client, _ = selected

    async def fail(*_):
        raise TimeoutError(PRIVATE)
    monkeypatch.setattr(MaskingDetector, "detect", fail)
    settings.DCM_ASSISTANT_PROTECTED_INPUT = (lambda *_: None) if kind == "ordinary" else (
        lambda *_: ProtectedInputSpec("test-source", "release", "v1", None if kind == "invalid_profile" else kind))
    if kind == "invalid_profile":
        monkeypatch.setattr(disclosure, "_profile", lambda *_: (_ for _ in ()).throw(ValueError()))
    if kind in ("free_text", "invalid_profile"):
        with pytest.raises(DriverError, match="protected_content_unavailable"):
            async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
        assert client.requests == []
    else:
        async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
        assert len(client.requests) == 1


def test_tool_continuation_and_cache_isolation(selected, settings, monkeypatch):
    (user, chat), _, calls = selected
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1", "birth_date")
    client = CapturingProvider(use_tool=True)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec("lookup", "Lookup", "Lookup", {},
        lambda *_: (ProtectedPayload("test-source", "tool", "v1", {"selected": PRIVATE, "other": PRIVATE}),
                   [{"label": "suppressed"}]))])
    async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    assert len(client.requests) == 2
    assert PRIVATE not in json.dumps(client.requests[0])
    assert PRIVATE in json.dumps(client.requests[1])
    tool_text = next(row["output"] for row in client.requests[1]["input"]
                     if row.get("type") == "function_call_output")
    assert json.loads(tool_text) == {"selected": "[MASKED]", "other": PRIVATE}
    assert "suppressed" not in json.dumps(client.requests)
    assert [text for text, _ in calls] == [PRIVATE]
    session = disclosure.open_session(user, chat, workload="chat", route="openai_api")
    payload = {"selected": PRIVATE}
    first = async_to_sync(session.prepare)(ProtectedPayload("test-source", "cache", "v1", payload, {}))
    second = async_to_sync(session.prepare)(ProtectedPayload("test-source", "cache", "v1", payload, {("selected",): "birth_date"}))
    assert first == payload and second == {"selected": "[MASKED]"}


@pytest.mark.parametrize("variant", ["missing", "not_ready", "target", "completion_only"])
def test_unavailable_capability_refuses_before_provider(selected, settings, variant):
    (user, chat), client, _ = selected
    use_modes(settings, "standard", ready=variant != "not_ready")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    if variant == "missing":
        settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    elif variant == "target":
        # The declaration targets another environment than the one the app runs in.
        settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
            1, "synthetic", "other", {"chat": WorkloadMasking(True)})
    elif variant == "completion_only":
        use_modes(settings, "standard", workload="completion")
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ordinary", emit)
    assert client.requests == []


@pytest.mark.parametrize("declared", ["workload_mode", "route_mode"])
def test_a_workload_declaring_context_is_refused(selected, settings, declared):
    (user, chat), client, _ = selected
    settings.DCM_AI_POLICY_APP_ID = "synthetic"
    settings.DCM_AI_POLICY_ENVIRONMENT = "test"
    entry = (WorkloadMasking(True, "context") if declared == "workload_mode"
             else WorkloadMasking(True, "standard", False, None, (("openai_api", "context"),)))
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(1, "synthetic", "test", {"chat": entry})
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date")
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ordinary", emit)
    assert client.requests == []


def test_changed_exclusions_refuse_replay(selected, settings):
    (user, chat), client, _ = selected
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None, exclude_message=True)
    async_to_sync(turns.run_turn)(chat, user, "first", emit)
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "second", emit)
    assert len(client.requests) == 1


def test_revoked_release_refuses_continuation(selected, settings, protected_setup):  # noqa: F811
    (user, chat), client, _ = selected
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    async_to_sync(turns.run_turn)(chat, user, "first", emit)
    protected_setup["release_allowed"] = False
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "second", emit)
    assert len(client.requests) == 1


def test_tool_output_is_not_scanned_beyond_its_rules(selected, settings, monkeypatch):
    (user, chat), _, _ = selected
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date")
    client = CapturingProvider(use_tool=True)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec(
        "lookup", "Lookup", "Lookup", {}, lambda *_: ({"plain": f"found {PRIVATE}"}, []))])
    async_to_sync(turns.run_turn)(chat, user, "ask", emit)
    tool_text = next(row["output"] for row in client.requests[1]["input"]
                     if row.get("type") == "function_call_output")
    assert PRIVATE in tool_text


@pytest.mark.parametrize("bad", [(("selected",),), ("x",), [["a"]], (("",),)])
def test_exclusion_conflicting_with_mandatory_rule_or_malformed_refuses(selected, bad):
    (user, chat), _, _ = selected
    session = disclosure.open_session(user, chat, workload="chat", route="openai_api")
    session.mode()
    value = ProtectedPayload("test-source", "x", "v1", {"selected": PRIVATE, "date": "d"},
                             {("selected",): "free_text"}, bad)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(session.prepare)(value)


def test_detector_failure_while_masking_exposes_nothing(selected, settings, monkeypatch):
    (user, chat), client, _ = selected
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("free_text")

    async def fail(*_):
        raise TimeoutError(PRIVATE)
    monkeypatch.setattr(MaskingDetector, "detect", fail)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, f"ask {PRIVATE}", emit)
    assert client.requests == []


def test_tool_output_applies_mandatory_rules_and_exclusions(selected, settings, monkeypatch):
    (user, chat), _, calls = selected
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date")
    client = CapturingProvider(use_tool=True)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    selection = FieldSelection("test-source", content={("dob",): "birth_date"}, exclude_content=(("public",),))
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec(
        "lookup", "Lookup", "Lookup", {}, lambda *_: (
            {"dob": "synthetic date", "public": f"public {PRIVATE}", "plain": f"found {PRIVATE}"}, []),
        masking=(selection,))])
    async_to_sync(turns.run_turn)(chat, user, "ask", emit)
    tool_text = next(row["output"] for row in client.requests[1]["input"]
                     if row.get("type") == "function_call_output")
    result = json.loads(tool_text)
    assert result["dob"] == "[MASKED]"
    assert result["public"] == f"public {PRIVATE}" and result["plain"] == f"found {PRIVATE}"


@pytest.mark.parametrize("change", ["category_rules", "category_exclusions", "context_exclusions"])
def test_changed_declarations_refuse_replay(selected, settings, change):
    (user, chat), client, _ = selected
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    async_to_sync(turns.run_turn)(chat, user, "first", emit)
    if change == "category_rules":
        settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": ProtectedCategory(
            "baseline", {("selected",): "free_text"})}
    elif change == "category_exclusions":
        settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": ProtectedCategory(
            "baseline", {("selected",): "free_text", ("date",): "birth_date"}, (("other",),))}
    else:
        settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None, exclude_context=(("raw",),))
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "second", emit)
    assert len(client.requests) == 1


def test_capability_revoked_between_provider_rounds_exposes_nothing(selected, settings, monkeypatch):
    (user, chat), _, _ = selected
    use_modes(settings, "standard")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    client = CapturingProvider(use_tool=True)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))

    def revoke(*_):
        use_modes(settings, "standard", ready=False)
        return ({"plain": f"found {PRIVATE}"}, [])
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec("lookup", "Lookup", "Lookup", {}, revoke)])
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ask", emit)
    assert len(client.requests) == 1 and PRIVATE not in sent(client)


@pytest.fixture
def completion_setup(selected, settings, monkeypatch):
    from types import SimpleNamespace
    from django_core_micha.assistant import completion
    (user, _), _, _ = selected
    driver = SimpleNamespace(calls=[])

    async def stream(**kwargs):
        driver.calls.append(kwargs)
        yield {"type": "delta", "text": "answer"}
    driver.stream = stream
    monkeypatch.setattr(completion, "_make_driver", lambda *a: driver)
    return completion, user, driver


def _complete(completion_setup, **extra):
    completion, user, _ = completion_setup
    return async_to_sync(completion.acomplete)(
        user, prompt=ProtectedPayload("test-source", "release", "v1", {"selected": PRIVATE}, {}),
        model=OPENAI_MODEL, effort="low", **extra)


def test_completion_supports_standard_only_and_rechecks(completion_setup, settings):
    _, _, driver = completion_setup
    use_modes(settings, "standard", workload="completion")
    assert _complete(completion_setup).text == "answer"
    assert len(driver.calls) == 1
    use_modes(settings, "context", workload="completion")
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        _complete(completion_setup)
    use_modes(settings, "standard", workload="completion", ready=False)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        _complete(completion_setup)
    assert len(driver.calls) == 1


def test_completion_rechecks_capability_before_the_provider_call(completion_setup, settings, monkeypatch):
    from django_core_micha.assistant.drivers import base
    _, _, driver = completion_setup
    use_modes(settings, "standard", workload="completion")
    prepare = base.prepare_provider_text

    async def revoke_after_prepare(value, session):
        result = await prepare(value, session)
        use_modes(settings, "standard", workload="completion", ready=False)
        return result
    monkeypatch.setattr(base, "prepare_provider_text", revoke_after_prepare)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        _complete(completion_setup)
    assert driver.calls == []


def _tool_turn(settings, monkeypatch, content, selection):
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date")
    client = CapturingProvider(use_tool=True)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec(
        "lookup", "Lookup", "Lookup", {}, lambda *_: (content, []), masking=(selection,))])
    return client


def _tool_output(client):
    return next(row["output"] for row in client.requests[1]["input"] if row.get("type") == "function_call_output")


@pytest.mark.parametrize("as_text", [False, True])
def test_same_tool_declaration_gives_the_same_minimum_protection(selected, settings, monkeypatch, as_text):
    (user, chat), _, calls = selected
    content = {"dob": "synthetic date", "public": f"public {PRIVATE}"}
    selection = FieldSelection("test-source", content={("dob",): "birth_date"}, exclude_content=(("public",),))
    client = _tool_turn(settings, monkeypatch, json.dumps(content) if as_text else content, selection)
    async_to_sync(turns.run_turn)(chat, user, "ask", emit)
    result = json.loads(_tool_output(client))
    assert result["dob"] == "[MASKED]" and "synthetic date" not in sent(client)
    assert result["public"] == f"public {PRIVATE}"
    # Keys and excluded values never reach the detector.
    assert all("dob" not in text and "public" not in text for text, _ in calls)


def test_outer_rule_beside_a_nested_payload_still_applies(selected, settings, monkeypatch):
    (user, chat), _, _ = selected
    node = ProtectedPayload("test-source", "tool", "v1", {"selected": PRIVATE})
    selection = FieldSelection("test-source", content={("dob",): "birth_date"})
    client = _tool_turn(settings, monkeypatch, {"dob": "synthetic date", "outer": node}, selection)
    async_to_sync(turns.run_turn)(chat, user, "ask", emit)
    result = json.loads(_tool_output(client))
    assert result["dob"] == "[MASKED]" and PRIVATE not in json.dumps(result)
