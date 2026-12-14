import pytest
from asgiref.sync import async_to_sync

from django_core_micha.assistant import turns
from django_core_micha.assistant.subscription_route import check_subscription_evidence as real_subscription_evidence
from django_core_micha.assistant.disclosure import ProtectedCategory, ProtectedInputSpec
from django_core_micha.assistant.drivers import openai_api
from django_core_micha.assistant.drivers.base import DriverError, invoke_tool
from django_core_micha.assistant.hooks import ToolSpec
from django_core_micha.assistant.tests.test_chat_field_selection import selected
from django_core_micha.assistant.tests.test_protected_input import chat_setup, emit, protected_setup

pytestmark = pytest.mark.django_db


def test_invalid_contract_refuses_ordinary_chat(selected, settings):
    (user, chat), client, _ = selected
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "invalid"
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ordinary", emit)
    assert client.requests == []


def test_legacy_record_cannot_replay_under_selection(selected, settings):
    (user, chat), client, _ = selected
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "legacy"
    settings.DCM_ASSISTANT_PROTECTED_CATEGORIES = {"test-source": ProtectedCategory("baseline", {})}
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: ProtectedInputSpec("test-source", "release", "v1")
    # Legacy's detector is enabled by the shared synthetic profile.
    async_to_sync(turns.run_turn)(chat, user, "ordinary", emit)
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "field_selection"
    frames = []
    async def collect(frame):
        frames.append(frame)
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "follow-up", collect)
    assert len(client.requests) == 1
    assert {"type": "notice", "code": "protected_history_unverified"} in frames


def test_unprotected_tool_sources_remain_available(selected):
    (user, chat), _, calls = selected
    source = {"label": "Synthetic Alice", "reference": "example"}
    tool = ToolSpec("lookup", "Lookup", "Lookup", {}, lambda *_: ("ordinary", [source]))
    content, sources = async_to_sync(invoke_tool)(tool, user, chat, {}, "cloud")
    assert content == "ordinary" and sources == [source]
    assert calls == []


def test_modes_missing_capability_refuses_ordinary_chat(selected, settings):
    (user, chat), client, calls = selected
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = None
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ordinary", emit)
    assert client.requests == []
    assert calls == []


def test_context_requires_input_spec(selected, settings):
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
    (user, chat), client, calls = selected
    settings.DCM_AI_POLICY_APP_ID = "synthetic"
    settings.DCM_AI_POLICY_ENVIRONMENT = "test"
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
        1, "synthetic", "test", {"chat": WorkloadMasking(True, "context", True)})
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "ordinary", emit)
    assert client.requests == []
    assert calls == []

@pytest.fixture
def group_chat(selected, settings, monkeypatch):
    from types import SimpleNamespace
    from django_core_micha.ai_policy import group_selection
    from django_core_micha.assistant import group_chat_selection, views
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking

    (user, chat), client, _ = selected
    chat.scope = "project-one"
    chat.save(update_fields=["scope"])
    family = {"provider": "claude", "family": "sonnet", "source_id": "api",
              "model_id": "synthetic-api", "capabilities": ["chat"], "efforts": ["low"]}
    access = {"allowed": {"api": ["synthetic-api"]},
              "standard": {"source_id": "api", "model_id": "synthetic-api"},
              "masking": {"api": {"route": "anthropic_api", "mode": "standard"},
                          "cli": {"route": "claude_subscription", "mode": "standard"}},
              "families": [family], "verified_execution": [], "claude_subscription": False}
    state = SimpleNamespace(pk=1, app_id="synthetic", environment="test", revision=7,
                            access={"operator": access, "user": access}, families=[family])
    billing = SimpleNamespace(group="operator")
    grant = SimpleNamespace(revision="grant-1")
    cli = {"provider": "claude", "family": "sonnet", "source_id": "cli", "driver": "claude_cli",
           "model": "synthetic-cli", "capabilities": ["chat"], "efforts": ["low"]}
    settings.DCM_AI_POLICY_ENABLED = True
    settings.DCM_AI_POLICY_APP_ID = settings.DCM_BILLING_APP = "synthetic"
    settings.DCM_AI_POLICY_ENVIRONMENT = "test"
    settings.DCM_AI_POLICY_SOURCES = {
        "api": {"driver": "anthropic_api", "credential_setting": "SYNTHETIC_API_KEY"},
        "cli": {"driver": "claude_cli"}}
    settings.SYNTHETIC_API_KEY = "synthetic"
    settings.DCM_ASSISTANT_CATALOGUE = [{"provider": "claude", "family": "sonnet", "efforts": ["low"]}]
    settings.DCM_ASSISTANT_SCOPE_PERMISSION = lambda *_: True
    settings.DCM_ASSISTANT_MASKING_CONTRACT = "modes"
    settings.DCM_ASSISTANT_MASKING_CAPABILITY = MaskingCapability(
        1, "synthetic", "test", {"chat": WorkloadMasking(
            ready=True, routes=("anthropic_api", "claude_cli"), subscription_support=1)})
    settings.DCM_ASSISTANT_PROTECTED_INPUT = lambda *_: None
    monkeypatch.setattr(group_selection, "current_policy", lambda: state)
    monkeypatch.setattr(group_selection, "refresh_policy", lambda: None)
    monkeypatch.setattr(group_chat_selection, "current_policy", lambda: state)
    monkeypatch.setattr(group_chat_selection, "refresh_policy", lambda: None)
    monkeypatch.setattr(views, "current_policy", lambda: state)
    monkeypatch.setattr(turns, "refresh_policy", lambda: None)
    monkeypatch.setattr("django_core_micha.billing.effective.resolve_effective_billing", lambda **_: billing)
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.source_available", lambda row: True)
    monkeypatch.setattr(group_selection, "source_available", lambda row: True)
    monkeypatch.setattr("django_core_micha.assistant.catalogue.source_available", lambda row: True)
    monkeypatch.setattr("django_core_micha.assistant.operator_route.operator_resolution",
                        lambda *args, **kwargs: (SimpleNamespace(driver="claude_cli", row=cli), grant))
    monkeypatch.setattr("django_core_micha.assistant.subscription_route.check_subscription_evidence",
                        lambda *args: "verified")
    return SimpleNamespace(user=user, chat=chat, client=client, state=state, billing=billing,
                           group_selection=group_selection)


def _public_choices(fixture):
    from rest_framework.test import APIRequestFactory, force_authenticate
    from django_core_micha.assistant.views import CatalogueView

    request = APIRequestFactory().get("/", {"chat": str(fixture.chat.pk)})
    force_authenticate(request, user=fixture.user)
    response = CatalogueView.as_view()(request)
    assert response.status_code == 200
    return response.data["entries"]


def _choice(entry):
    return {"entry": entry["id"], "policy_revision": entry["policy_revision"], "effort": "low"}


def test_group_public_choices_and_paid_turn_binding(group_chat):
    f = group_chat
    choices = _public_choices(f)
    assert {entry["route_label"] for entry in choices} == {"Anthropic API", "Claude-Abo"}
    assert all("source_id" not in entry for entry in choices)
    paid = next(entry for entry in choices if entry["route_label"] == "Anthropic API")
    turn = async_to_sync(turns.run_turn)(f.chat, f.user, "synthetic", emit, selection=_choice(paid))
    turn.refresh_from_db()
    assert (turn.selection_id, turn.policy_revision, turn.driver, turn.source_id) == (
        paid["id"], 7, "anthropic_api", "api")
    assert len(f.client.requests) == 1


@pytest.mark.parametrize("failure", ["stale", "project", "role", "mode", "legacy", "missing", "revoked"])
def test_group_rejected_choices_never_dispatch(group_chat, monkeypatch, failure):
    f = group_chat
    choices = _public_choices(f)
    paid = next(entry for entry in choices if entry["route_label"] == "Anthropic API")
    selection = _choice(paid)
    if failure == "stale":
        f.state.revision += 1
    elif failure == "project":
        f.chat.scope = "project-two"
        f.chat.save(update_fields=["scope"])
    elif failure == "role":
        selection["group"] = "operator"
        f.billing.group = "user"
    elif failure == "mode":
        selection["mode"] = "standard"
    elif failure == "legacy":
        selection["entry"] = "claude:sonnet"
    elif failure == "missing":
        selection = None
    else:
        f.state.access["operator"]["allowed"] = {}
    with pytest.raises(DriverError, match="invalid_selection"):
        async_to_sync(turns.run_turn)(f.chat, f.user, "synthetic", emit, selection=selection)
    assert f.client.requests == []


def test_group_queued_choice_is_rechecked_before_paid_dispatch(group_chat, monkeypatch):
    f = group_chat
    paid = next(entry for entry in _public_choices(f) if entry["route_label"] == "Anthropic API")
    def revoke(*args, **kwargs):
        f.state.revision += 1
        return None
    monkeypatch.setattr(turns, "build_turn_context", revoke)
    with pytest.raises(DriverError, match="invalid_selection|access_lost"):
        async_to_sync(turns.run_turn)(f.chat, f.user, "synthetic", emit, selection=_choice(paid))
    assert f.client.requests == []
    turn = f.chat.turns.get()
    assert turn.selection_id == paid["id"] and turn.policy_revision == 7
    with pytest.raises(DriverError, match="invalid_selection"):
        turns._recheck_managed_turn(turn, f.user)
    assert f.client.requests == []


def test_group_revoked_subscription_cannot_fall_back_to_paid(group_chat, monkeypatch):
    f = group_chat
    subscription = next(entry for entry in _public_choices(f) if entry["route_label"] == "Claude-Abo")
    monkeypatch.setattr("django_core_micha.assistant.operator_route.operator_resolution",
                        lambda *args, **kwargs: (None, None))
    with pytest.raises(DriverError, match="invalid_selection"):
        async_to_sync(turns.run_turn)(f.chat, f.user, "synthetic", emit, selection=_choice(subscription))
    assert f.client.requests == []


def test_group_subscription_dispatches_with_current_grant(group_chat, monkeypatch):
    f = group_chat
    calls = []
    class Driver:
        async def stream(self, **kwargs):
            calls.append(kwargs)
            yield {"type": "delta", "text": "ok"}
    monkeypatch.setattr(turns, "_make_driver", lambda *args: Driver())
    subscription = next(entry for entry in _public_choices(f) if entry["route_label"] == "Claude-Abo")
    turn = async_to_sync(turns.run_turn)(f.chat, f.user, "synthetic", emit, selection=_choice(subscription))
    assert turn.driver == "claude_cli"
    assert len(calls) == 1 and calls[0]["credential"] == ""
    assert f.client.requests == []


def test_managed_completion_rechecks_subscription_grant(group_chat, monkeypatch):
    from django_core_micha.assistant.completion import _managed_completion
    from django_core_micha.ai_policy import group_selection
    f = group_chat
    row = {"entry_id": "completion-choice", "policy_revision": 7, "driver": "claude_cli",
           "model": "synthetic-cli", "source_id": "cli", "provider": "claude", "family": "sonnet",
           "efforts": ["low"], "grant_revision": "7:local-1", "masking_contract": "modes",
           "masking_mode": "standard"}
    monkeypatch.setattr(group_selection, "resolve_group_selection", lambda *args, **kwargs: dict(row))
    selected = _managed_completion(f.user, f.chat.scope, row["entry_id"], 7, "low")
    assert selected.credential == ""
    row["grant_revision"] = "7:local-2"
    with pytest.raises(ValueError, match="invalid_selection"):
        _managed_completion(f.user, f.chat.scope, row["entry_id"], 7, "low", selected)
    assert f.client.requests == []


def test_group_create_and_update_validate_current_selection(group_chat):
    from rest_framework.test import APIRequestFactory, force_authenticate
    from django_core_micha.assistant.models import AssistantChat
    from django_core_micha.assistant.views import ChatListCreateView, ChatDetailView
    f = group_chat
    paid = next(entry for entry in _public_choices(f) if entry["route_label"] == "Anthropic API")
    factory = APIRequestFactory()
    def request(method, view, data, **kwargs):
        req = getattr(factory, method)("/", data, format="json")
        force_authenticate(req, user=f.user)
        return view.as_view()(req, **kwargs)
    created = request("post", ChatListCreateView, {"scope": f.chat.scope, "selection": _choice(paid)})
    assert created.status_code == 201
    chat = AssistantChat.objects.get(pk=created.data["id"])
    assert chat.selected_entry_id == paid["id"]
    updated = request("patch", ChatDetailView, {"selection": _choice(paid)}, chat_id=chat.pk)
    assert updated.status_code == 200
    f.state.revision += 1
    assert request("post", ChatListCreateView, {"scope": f.chat.scope, "selection": _choice(paid)}).data["code"] == "invalid_selection"
    assert request("patch", ChatDetailView, {"selection": _choice(paid)}, chat_id=chat.pk).data["code"] == "invalid_selection"
    chat.refresh_from_db()
    assert chat.selected_entry_id == paid["id"] and chat.selected_policy_revision == 7


def test_websocket_forwards_selection_to_turn(group_chat, monkeypatch):
    import json
    from unittest.mock import AsyncMock
    from django_core_micha.assistant import consumers
    f = group_chat
    paid = next(entry for entry in _public_choices(f) if entry["route_label"] == "Anthropic API")
    choice = _choice(paid)
    run = AsyncMock()
    monkeypatch.setattr(consumers, "run_turn", run)
    monkeypatch.setattr(consumers, "availability_reason", lambda *args: None)
    monkeypatch.setattr(consumers, "can_view_chat", lambda *args: True)
    c = consumers.ChatConsumer()
    c.chat, c.scope, c.task = f.chat, {"user": f.user}, None
    c.frames = __import__("collections").deque()
    c._session_valid = AsyncMock(return_value=True)
    c.get_object = AsyncMock(return_value=f.chat)
    c.send_json = AsyncMock()
    async def send():
        await c.receive(text_data=json.dumps({"type": "send", "message": "synthetic", "selection": choice}))
        await c.task
    async_to_sync(send)()
    assert run.await_args.kwargs["selection"] == choice


def test_v2_subscription_only_fresh_catalogue_and_create(group_chat, settings, monkeypatch):
    from rest_framework.test import APIRequestFactory, force_authenticate
    from django_core_micha.assistant.models import AssistantChat
    from django_core_micha.assistant.subscription_route import SubscriptionEvidence
    from django_core_micha.assistant.views import CatalogueView, ChatListCreateView

    f = group_chat
    access = f.state.access["operator"]
    f.state.access["contract_version"] = 2
    access["claude_subscription"] = {"chat": {"source_id": "cli", "model_id": "synthetic-cli",
        "allowed": ["synthetic-cli"], "mode": "standard"}, "completion": False}
    settings.DCM_ASSISTANT_CATALOGUE.append({"source_id": "cli", "driver": "claude_cli",
        "model": "synthetic-cli", "subscription_family": "sonnet", "efforts": ["low"],
        "capabilities": ["chat"]})
    seen = []
    def evidence(user, workload, chat):
        seen.append((chat._state.adding, chat.scope))
        return SubscriptionEvidence(user.pk, workload, "current", True, user.pk, chat.pk)
    settings.DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE = evidence
    monkeypatch.setattr("django_core_micha.assistant.subscription_route.check_subscription_evidence",
                        real_subscription_evidence)
    factory = APIRequestFactory()
    def call(view, method, data):
        request = getattr(factory, method)("/", data, format="json")
        force_authenticate(request, user=f.user)
        return view.as_view()(request)

    catalogue = call(CatalogueView, "get", {"scope": f.chat.scope})
    assert catalogue.status_code == 200
    choices = catalogue.data["entries"]
    assert {row["route_label"] for row in choices} == {"Anthropic API", "Claude-Abo"}
    assert catalogue.data["default"]["entry"] == next(row["id"] for row in choices
                                                       if row["route_label"] == "Claude-Abo")
    created = call(ChatListCreateView, "post", {"scope": f.chat.scope})
    assert created.status_code == 201
    chat = AssistantChat.objects.get(pk=created.data["id"])
    assert (chat.selected_driver, chat.selected_model) == ("claude_cli", "synthetic-cli")
    assert all(adding and scope == f.chat.scope for adding, scope in seen)
    assert real_subscription_evidence(f.user, "chat", chat) == "current"
    with pytest.raises(DriverError):
        real_subscription_evidence(f.user, "chat", AssistantChat(owner=f.user, scope=f.chat.scope))

    settings.DCM_ASSISTANT_CATALOGUE.pop()
    unavailable = call(CatalogueView, "get", {"scope": f.chat.scope})
    assert unavailable.data["default"] is None
    assert call(ChatListCreateView, "post", {"scope": f.chat.scope}).status_code == 400
    settings.DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE = lambda *_: None
    unavailable = call(CatalogueView, "get", {"scope": f.chat.scope})
    assert unavailable.data["default"] is None
    assert call(ChatListCreateView, "post", {"scope": f.chat.scope}).status_code == 400
    paid = next(row for row in unavailable.data["entries"] if row["route_label"] == "Anthropic API")
    created = call(ChatListCreateView, "post", {"scope": f.chat.scope, "selection": _choice(paid)})
    assert created.status_code == 201
    assert AssistantChat.objects.get(pk=created.data["id"]).selected_driver == "anthropic_api"
