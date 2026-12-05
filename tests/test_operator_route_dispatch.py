import uuid

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings

from django_core_micha.ai_policy.policy import apply_policy
from django_core_micha.assistant.models import AssistantChat
from django_core_micha.assistant.operator_route import OperatorRouteGrant


pytestmark = pytest.mark.django_db


def _policy(revision=1, operator=True):
    value = {
        "app_id": "operator-route-test", "environment": "staging", "revision": revision,
        "allowed": {"ordinary": ["paid-model"], "operator": ["operator-model"]},
        "standard": {"source_id": "ordinary", "model_id": "paid-model"},
        "families": [{"provider": "openai", "family": "sol", "source_id": "ordinary",
                      "model_id": "paid-model", "capabilities": ["chat", "completion"],
                      "efforts": ["medium"]}],
        "default_family": {"provider": "openai", "family": "sol"},
    }
    if operator:
        value["operator_route"] = {"contract_version": 2, "route": {"source_id": "operator",
            "model_id": "operator-model", "provider": "openai", "family": "sol"}}
    return value


@pytest.fixture
def configured(monkeypatch):
    from django_core_micha.ai_policy import resolver
    monkeypatch.setattr(resolver, "find_spec", lambda name: object() if name == "openai" else None)
    settings = override_settings(DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID="operator-route-test",
        DCM_AI_POLICY_ENVIRONMENT="staging", DCM_AI_POLICY_SOURCES={
            "ordinary": {"driver": "openai_api", "credential_setting": "ORDINARY_KEY", "billing_source": "paid"},
            "operator": {"driver": "openai_api", "credential_setting": "OPERATOR_KEY", "billing_source": "operator"},
        }, ORDINARY_KEY="ordinary-secret", OPERATOR_KEY="operator-secret",
        DCM_ASSISTANT_CATALOGUE=[{"provider": "openai", "family": "sol", "efforts": ["medium"],
                                  "capabilities": ["chat", "completion"]}],
        DCM_ASSISTANT_SCOPE_PERMISSION=lambda *_args: True, DCM_ASSISTANT_TURN_VALIDITY=lambda *_args: True,
        DCM_ASSISTANT_USAGE_HOOK=lambda *_args: None, DCM_AI_USAGE_SETTLEMENT_HOOK=lambda *_args: None)
    settings.enable(); apply_policy(_policy())
    try:
        yield settings
    finally:
        settings.disable()


def _user():
    return get_user_model().objects.create_user(username=f"operator-{uuid.uuid4()}", password="synthetic-password")


def _chat(user):
    return AssistantChat.objects.create(owner=user, selected_effort="medium")


def _prepare(monkeypatch, calls):
    from django_core_micha.assistant import turns
    class Driver:
        async def stream(self, **kwargs):
            calls.append((kwargs["model"], kwargs["source_id"]))
            yield {"type": "usage", "usage": {"input_tokens": 1, "output_tokens": 1, "reported": True}}
            yield {"type": "delta", "text": "ok"}
    monkeypatch.setattr(turns, "_make_driver", lambda *_args: Driver())
    monkeypatch.setattr(turns, "build_system_prompt", lambda *_args: "system")
    monkeypatch.setattr(turns, "build_turn_context", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(turns, "tools_for_chat", lambda *_args: [])
    monkeypatch.setattr(turns, "prompt_version", lambda: "")
    return turns


def test_authorized_operator_route_is_recorded_and_dispatched(configured, monkeypatch):
    user, chat, calls = _user(), None, []
    chat = _chat(user); turns = _prepare(monkeypatch, calls)
    async def emit(_frame): pass
    with override_settings(DCM_ASSISTANT_OPERATOR_ROUTE=lambda *_args: OperatorRouteGrant("1")):
        result = async_to_sync(turns.run_turn)(chat, user, "hello", emit)
    assert (result.source_id, result.model, result.provider, result.family, result.billing_source) == (
        "operator", "operator-model", "openai", "sol", "operator")
    assert result.operator_route_required and calls == [("operator-model", "operator")]


def test_no_hook_and_opt_out_keep_ordinary_dispatch(configured, monkeypatch):
    user, chat, calls = _user(), None, []
    chat = _chat(user)
    turns = _prepare(monkeypatch, calls)
    async def emit(_frame): pass
    result = async_to_sync(turns.run_turn)(chat, user, "hello", emit)
    assert (result.source_id, result.model) == ("ordinary", "paid-model") and calls == [("paid-model", "ordinary")]
    with override_settings(DCM_ASSISTANT_OPERATOR_ROUTE=lambda *_args: None):
        result = async_to_sync(turns.run_turn)(chat, user, "again", emit)
    assert (result.source_id, result.model) == ("ordinary", "paid-model")


def test_required_stale_operator_route_fails_closed(configured):
    from django_core_micha.assistant.drivers.base import DriverError
    from django_core_micha.assistant.turns import _start
    user = _user()
    with override_settings(DCM_ASSISTANT_OPERATOR_ROUTE=lambda *_args: OperatorRouteGrant("stale")):
        with pytest.raises(DriverError, match="operator_route_unavailable"):
            _start(_chat(user).pk, user.pk, "hello")


def test_forged_operator_selection_never_selects_route(configured):
    from django_core_micha.assistant.turns import _start
    user = _user()
    chat = AssistantChat.objects.create(owner=user, selected_source_id="operator", selected_driver="openai_api",
        selected_model="operator-model", selected_provider="openai", selected_family="sol", selected_effort="medium")
    turn = _start(chat.pk, user.pk, "forged")
    assert (turn.source_id, turn.model) == ("ordinary", "paid-model")


def test_required_recheck_revocation_fails_before_provider(configured, monkeypatch):
    from django_core_micha.assistant.drivers.base import DriverError
    state = {"grant": True}
    user, chat, calls = _user(), None, []
    chat = _chat(user); turns = _prepare(monkeypatch, calls)
    with override_settings(DCM_ASSISTANT_OPERATOR_ROUTE=lambda *_args: OperatorRouteGrant("1") if state["grant"] else None):
        queued = turns._start(chat.pk, user.pk, "queued"); state["grant"] = False
        monkeypatch.setattr(turns, "_start", lambda *_args: queued)
        async def emit(_frame): pass
        with pytest.raises(DriverError, match="operator_route_unavailable"):
            async_to_sync(turns.run_turn)(chat, user, "queued", emit)
    assert calls == []


def test_completion_does_not_consult_operator_route(configured, monkeypatch):
    from django_core_micha.assistant import completion
    calls = []
    class Driver:
        async def stream(self, **kwargs):
            calls.append((kwargs["model"], kwargs["source_id"]))
            yield {"type": "usage", "usage": {"input_tokens": 1, "output_tokens": 1, "reported": True}}
            yield {"type": "delta", "text": "ordinary completion"}
    monkeypatch.setattr(completion, "_make_driver", lambda *_args: Driver())
    with override_settings(DCM_ASSISTANT_OPERATOR_ROUTE=lambda *_args: OperatorRouteGrant("1")):
        result = async_to_sync(completion.acomplete)(_user(), prompt="complete", provider="openai", family="sol")
    assert result.text == "ordinary completion" and calls == [("paid-model", "ordinary")]


def test_unmanaged_chat_creates_turn(configured, monkeypatch):
    from django_core_micha.assistant import turns
    monkeypatch.setattr(turns, "default_entry", lambda user: {"driver": "openai_api", "model": "test", "efforts": ["medium"]})
    monkeypatch.setattr(turns, "validate", lambda *_: None)
    user = _user()
    with override_settings(DCM_AI_POLICY_ENABLED=False):
        turn = turns._start(_chat(user).pk, user.pk, "hello")
    assert turn.operator_route_required is False


def test_v1_route_dispatches_family_model(configured, monkeypatch):
    payload = _policy(2)
    payload["operator_route"] = {"contract_version": 1, "route": {
        "source_id": "ordinary", "provider": "openai", "family": "sol"}}
    apply_policy(payload)
    user = _user(); chat = _chat(user); calls = []
    turns = _prepare(monkeypatch, calls)
    async def emit(_frame): pass
    with override_settings(DCM_ASSISTANT_OPERATOR_ROUTE=lambda *_: OperatorRouteGrant("2")):
        result = async_to_sync(turns.run_turn)(chat, user, "hello", emit)
    assert result.operator_route_required
    from django_core_micha.assistant.operator_route import _route_matches
    assert _route_matches(result, payload["operator_route"]["route"])
    assert calls == [("paid-model", "ordinary")]


@pytest.mark.parametrize("failure", ["credential", "source"])
@pytest.mark.parametrize("required", [True, False])
def test_unavailable_route_never_silently_uses_paid_provider(configured, monkeypatch, failure, required):
    from django_core_micha.assistant.drivers.base import DriverError
    from django_core_micha.assistant import operator_route
    user = _user(); chat = _chat(user); calls = []
    turns = _prepare(monkeypatch, calls)
    if failure == "source":
        monkeypatch.setattr(operator_route, "source_available", lambda row: False)
    async def emit(_frame): pass
    settings = {"DCM_ASSISTANT_OPERATOR_ROUTE": lambda *_: OperatorRouteGrant("1", required=required)}
    if failure == "credential": settings["OPERATOR_KEY"] = ""
    with override_settings(**settings):
        if required:
            with pytest.raises(DriverError, match="operator_route_unavailable"):
                async_to_sync(turns.run_turn)(chat, user, "hello", emit)
            assert calls == []
        else:
            result = async_to_sync(turns.run_turn)(chat, user, "hello", emit)
            assert result.source_id == "ordinary"
            assert calls == [("paid-model", "ordinary")]
