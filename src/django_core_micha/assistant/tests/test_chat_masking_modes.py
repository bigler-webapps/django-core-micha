"""T2: chat under the modes contract (Standard and Context), synthetic data only."""
import json

import pytest
from asgiref.sync import async_to_sync

from django_core_micha.assistant import disclosure, turns
from django_core_micha.assistant.disclosure import (
    FieldSelection, ProtectedCategory, ProtectedInputSpec, ProtectedPayload,
)
from django_core_micha.assistant.drivers import openai_api
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.hooks import ToolSpec
from django_core_micha.assistant.masking_detector import MaskingDetector
from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
from django_core_micha.assistant.tests.test_chat_field_selection import PRIVATE, selected  # noqa: F401
from django_core_micha.assistant.tests.test_protected_input import chat_setup, emit, protected_setup  # noqa: F401
from django_core_micha.assistant.tests.test_protected_provider_disclosure import CapturingProvider
from django_core_micha.assistant.tests.test_chat_selection_boundaries import group_chat, _public_choices, _choice

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("contract", [None, "legacy", "field_selection", "modes"])
@pytest.mark.parametrize("protected", [False, True])
def test_managed_standard_contract_dispatch(group_chat, settings, contract, protected):
    f = group_chat
    if contract is None:
        del settings.DCM_ASSISTANT_MASKING_CONTRACT
    else:
        settings.DCM_ASSISTANT_MASKING_CONTRACT = contract
    if contract in (None, "legacy"):
        settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": ProtectedCategory("baseline", {})}
    settings.DCM_ASSISTANT_PROTECTED_INPUT = (spec("birth_date" if contract in ("field_selection", "modes") else None)
                                               if protected else lambda *_: None)
    paid = next(row for row in _public_choices(f) if row["route_label"] == "Anthropic API")
    row = async_to_sync(turns.run_turn)(f.chat, f.user, PRIVATE, emit, selection=_choice(paid))
    assert row.selection_id == paid["id"]
    assert len(f.client.requests) == 1
    if protected and contract in ("field_selection", "modes"):
        assert PRIVATE not in sent(f.client)


def test_managed_context_refuses_contract_downgrade_and_support_loss(group_chat, settings, monkeypatch):
    f = group_chat
    f.state.access["operator"]["masking"]["api"]["mode"] = "context"
    use_modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec()
    paid = next(row for row in _public_choices(f) if row["route_label"] == "Anthropic API")
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"
    assert _public_choices(f) == []
    with pytest.raises(DriverError):
        async_to_sync(turns.run_turn)(f.chat, f.user, PRIVATE, emit, selection=_choice(paid))
    assert f.client.requests == []
    use_modes(settings, "context")
    def revoke(*args, **kwargs):
        use_modes(settings, "context", ready=False)
        return None
    monkeypatch.setattr(turns, "build_turn_context", revoke)
    with pytest.raises(DriverError):
        async_to_sync(turns.run_turn)(f.chat, f.user, PRIVATE, emit, selection=_choice(paid))
    assert f.client.requests == []


def test_managed_profile_revoked_before_protected_dispatch(group_chat, settings, monkeypatch):
    f = group_chat
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date")
    paid = next(row for row in _public_choices(f) if row["route_label"] == "Anthropic API")
    monkeypatch.setattr(disclosure, "_profile", lambda *_: (_ for _ in ()).throw(ValueError()))
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(f.chat, f.user, PRIVATE, emit, selection=_choice(paid))
    assert f.client.requests == []


def use_modes(settings, mode="standard", *, ready=True, reviewed=True, workload="chat"):
    settings.DCM_AI_POLICY_APP_ID = "synthetic"
    settings.DCM_AI_POLICY_ENVIRONMENT = "test"
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
        1, "synthetic", "test", {workload: WorkloadMasking(ready, mode, reviewed)})


def spec(kind=None, **kwargs):
    return lambda *_: ProtectedInputSpec("test-source", "release", "v1", kind, **kwargs)


def context_payload(exclusions=None):
    value = {"selected": PRIVATE, "date": "synthetic date", "other": f"note {PRIVATE}"}
    return lambda *_, **__: {"raw": f"shell {PRIVATE}", "protected": ProtectedPayload(
        "test-source", "context", "v1", value, None, exclusions)}


def sent(client):
    return json.dumps(client.requests)


def test_standard_mode_keeps_field_selection_semantics(selected, settings, monkeypatch):
    (user, chat), client, calls = selected
    use_modes(settings, "standard")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date")
    monkeypatch.setattr(turns, "build_turn_context", context_payload())
    row = async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    assert row.protected_input["text"] == "[MASKED]"
    body = sent(client)
    assert "synthetic date" not in body
    # Standard never scans fields that no rule selects: the unselected note keeps its text.
    assert f"note {PRIVATE}" in body.replace("\\", "")


def test_context_scans_every_string_of_message_and_context(selected, settings, monkeypatch):
    (user, chat), client, calls = selected
    use_modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    monkeypatch.setattr(turns, "build_turn_context", context_payload())
    async_to_sync(turns.run_turn)(chat, user, f"ask {PRIVATE}", emit)
    assert PRIVATE not in sent(client)
    assert calls, "the detector ran for Context"


def test_context_exclusions_only_skip_additional_detection(selected, settings, monkeypatch):
    (user, chat), client, calls = selected
    use_modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None, exclude_message=True, exclude_context=(("raw",),))
    monkeypatch.setattr(turns, "build_turn_context", context_payload((("other",),)))
    async_to_sync(turns.run_turn)(chat, user, f"ask {PRIVATE}", emit)
    body = sent(client).replace("\\", "")
    assert f"ask {PRIVATE}" in body and f"shell {PRIVATE}" in body and f"note {PRIVATE}" in body
    # The mandatory selected field is still protected although everything else is excluded.
    assert body.count(PRIVATE) == 3  # message, shell and "other" only: "selected" is masked


@pytest.mark.parametrize("variant", ["missing", "not_ready", "unreviewed", "target", "completion_only"])
def test_unavailable_capability_refuses_before_provider(selected, settings, variant):
    (user, chat), client, _ = selected
    use_modes(settings, "context", ready=variant != "not_ready", reviewed=variant != "unreviewed")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    if variant == "missing":
        settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    elif variant == "target":
        settings.DCM_AI_POLICY_ENVIRONMENT = "other"
    elif variant == "completion_only":
        use_modes(settings, "standard", workload="completion")
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ordinary", emit)
    assert client.requests == []


def test_context_requires_detector_for_every_turn_without_spec(selected, settings):
    (user, chat), client, _ = selected
    use_modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ordinary", emit)
    assert client.requests == []


@pytest.mark.parametrize("flip", [("standard", "context"), ("context", "standard")])
def test_history_does_not_replay_across_modes(selected, settings, flip):
    (user, chat), client, _ = selected
    first, second = flip
    use_modes(settings, first)
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date")
    async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    use_modes(settings, second)
    frames = []

    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "follow-up", collect)
    assert len(client.requests) == 1
    assert {"type": "notice", "code": "protected_history_unverified"} in frames


def test_history_rollback_to_field_selection_refuses(selected, settings):
    (user, chat), client, _ = selected
    use_modes(settings, "standard")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date")
    async_to_sync(turns.run_turn)(chat, user, PRIVATE, emit)
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "follow-up", emit)
    assert len(client.requests) == 1


def test_changed_exclusions_refuse_replay(selected, settings):
    (user, chat), client, _ = selected
    use_modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None, exclude_message=True)
    async_to_sync(turns.run_turn)(chat, user, "first", emit)
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "second", emit)
    assert len(client.requests) == 1


def test_revoked_release_refuses_context_continuation(selected, settings, protected_setup):
    (user, chat), client, _ = selected
    use_modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    async_to_sync(turns.run_turn)(chat, user, "first", emit)
    protected_setup["release_allowed"] = False
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "second", emit)
    assert len(client.requests) == 1


@pytest.mark.parametrize("mode", ["standard", "context"])
def test_tool_output_scan_depends_on_mode(selected, settings, monkeypatch, mode):
    (user, chat), _, _ = selected
    use_modes(settings, mode)
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date" if mode == "standard" else None)
    client = CapturingProvider(use_tool=True)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec(
        "lookup", "Lookup", "Lookup", {}, lambda *_: ({"plain": f"found {PRIVATE}"}, []))])
    async_to_sync(turns.run_turn)(chat, user, "ask", emit)
    tool_text = next(row["output"] for row in client.requests[1]["input"]
                     if row.get("type") == "function_call_output")
    assert (PRIVATE in tool_text) == (mode == "standard")


def test_cache_does_not_cross_modes_or_exclusions(selected, settings):
    (user, chat), _, _ = selected
    payload = {"other": f"note {PRIVATE}"}

    def prepare(mode, exclusions=None):
        use_modes(settings, mode)
        session = disclosure.open_session(user, chat, workload="chat", route="openai_api")
        session.mode()
        return async_to_sync(session.prepare)(ProtectedPayload(
            "test-source", "cache", "v1", payload, {}, exclusions))
    standard = prepare("standard")
    context = prepare("context")
    excluded = prepare("context", ((("other",),)))
    assert standard == payload and PRIVATE not in json.dumps(context)
    assert excluded == payload


@pytest.mark.parametrize("bad", [(("selected",),), ("x",), [["a"]], (("",),)])
def test_exclusion_conflicting_with_mandatory_rule_or_malformed_refuses(selected, settings, bad):
    (user, chat), _, _ = selected
    use_modes(settings, "context")
    session = disclosure.open_session(user, chat, workload="chat", route="openai_api")
    session.mode()
    value = ProtectedPayload("test-source", "x", "v1", {"selected": PRIVATE, "date": "d"},
                             {("selected",): "free_text"}, bad)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(session.prepare)(value)


def test_forged_modes_fields_refuse_under_other_contracts(selected, settings):
    (user, chat), _, _ = selected
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"
    session = disclosure.open_session(user, chat, workload="chat", route="openai_api")
    value = ProtectedPayload("test-source", "x", "v1", {"selected": PRIVATE}, None, (("other",),))
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(session.prepare)(value)


def test_provider_failure_after_context_masking_exposes_nothing(selected, settings, monkeypatch):
    (user, chat), client, _ = selected
    use_modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)

    async def fail(*_):
        raise TimeoutError(PRIVATE)
    monkeypatch.setattr(MaskingDetector, "detect", fail)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, f"ask {PRIVATE}", emit)
    assert client.requests == []


def test_context_tool_output_applies_mandatory_rules_and_exclusions(selected, settings, monkeypatch):
    (user, chat), _, calls = selected
    use_modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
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
    assert result["public"] == f"public {PRIVATE}" and PRIVATE not in result["plain"]


@pytest.mark.parametrize("change", ["category_rules", "category_exclusions", "context_exclusions"])
def test_changed_declarations_refuse_replay(selected, settings, change):
    (user, chat), client, _ = selected
    use_modes(settings, "context")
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
    use_modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    client = CapturingProvider(use_tool=True)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))

    def revoke(*_):
        use_modes(settings, "context", ready=False)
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
    settings.DCM_ASSISTANT_CATALOGUE = [{"driver": "openai_api", "model": "m", "efforts": ["low"],
                                        "billing": "pay_per_use", "default": True}]
    driver = SimpleNamespace(calls=[])

    async def stream(**kwargs):
        driver.calls.append(kwargs)
        yield {"type": "delta", "text": "answer"}
    driver.stream = stream
    monkeypatch.setattr(completion, "_make_driver", lambda *a: driver)
    monkeypatch.setattr(completion, "resolve_credential", lambda *a: ("key", "deployment"))
    return completion, user, driver


def _complete(completion_setup, **extra):
    completion, user, _ = completion_setup
    return async_to_sync(completion.acomplete)(
        user, prompt=ProtectedPayload("test-source", "release", "v1", {"selected": PRIVATE}, {}),
        driver="openai_api", model="m", effort="low", **extra)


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


def test_context_tool_selection_for_another_category_refuses(selected, settings, monkeypatch):
    (user, chat), _, _ = selected
    use_modes(settings, "context")
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec(None)
    client = CapturingProvider(use_tool=True)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    other = FieldSelection("other-source", content={("dob",): "birth_date"})
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec(
        "lookup", "Lookup", "Lookup", {}, lambda *_: ({"dob": PRIVATE}, []), masking=(other,))])
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ask", emit)
    assert len(client.requests) == 1 and PRIVATE not in sent(client)


def _tool_turn(selected, settings, monkeypatch, mode, content, selection):
    (user, chat), _, calls = selected
    use_modes(settings, mode)
    settings.DCM_ASSISTANT_PROTECTED_INPUT = spec("birth_date" if mode == "standard" else None)
    client = CapturingProvider(use_tool=True)
    monkeypatch.setattr(turns, "_make_driver", lambda *_: openai_api.OpenAIDriver(client))
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_: [ToolSpec(
        "lookup", "Lookup", "Lookup", {}, lambda *_: (content, []), masking=(selection,))])
    return user, chat, client, calls


def _tool_output(client):
    return next(row["output"] for row in client.requests[1]["input"] if row.get("type") == "function_call_output")


@pytest.mark.parametrize("mode", ["standard", "context"])
@pytest.mark.parametrize("as_text", [False, True])
def test_same_tool_declaration_gives_the_same_minimum_protection(selected, settings, monkeypatch, mode, as_text):
    content = {"dob": "synthetic date", "public": f"public {PRIVATE}"}
    selection = FieldSelection("test-source", content={("dob",): "birth_date"}, exclude_content=(("public",),))
    user, chat, client, calls = _tool_turn(
        selected, settings, monkeypatch, mode, json.dumps(content) if as_text else content, selection)
    async_to_sync(turns.run_turn)(chat, user, "ask", emit)
    result = json.loads(_tool_output(client))
    assert result["dob"] == "[MASKED]" and "synthetic date" not in sent(client)
    assert result["public"] == f"public {PRIVATE}"
    # Keys and excluded values never reach the detector.
    assert all("dob" not in text and "public" not in text for text, _ in calls)


@pytest.mark.parametrize("path", [("outer", "selected"), ("outer",), ("rows", "*", "selected")])
def test_outer_rule_reaching_a_nested_payload_refuses_in_context(selected, settings, monkeypatch, path):
    node = ProtectedPayload("test-source", "tool", "v1", {"selected": PRIVATE})
    content = {"outer": node, "rows": [node]}
    selection = FieldSelection("test-source", content={path: "birth_date"})
    user, chat, client, _ = _tool_turn(selected, settings, monkeypatch, "context", content, selection)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ask", emit)
    assert len(client.requests) == 1


@pytest.mark.parametrize("mode", ["standard", "context"])
def test_outer_rule_beside_a_nested_payload_still_applies(selected, settings, monkeypatch, mode):
    node = ProtectedPayload("test-source", "tool", "v1", {"selected": PRIVATE})
    selection = FieldSelection("test-source", content={("dob",): "birth_date"})
    user, chat, client, _ = _tool_turn(
        selected, settings, monkeypatch, mode, {"dob": "synthetic date", "outer": node}, selection)
    async_to_sync(turns.run_turn)(chat, user, "ask", emit)
    result = json.loads(_tool_output(client))
    assert result["dob"] == "[MASKED]" and PRIVATE not in json.dumps(result)
