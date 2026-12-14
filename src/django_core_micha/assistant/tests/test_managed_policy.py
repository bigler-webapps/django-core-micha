import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.ai_policy.policy import apply_policy
from django_core_micha.assistant.models import AssistantChat
from django_core_micha.assistant.tests.test_chat_field_selection import selected  # noqa: F401
from django_core_micha.assistant.tests.test_protected_input import chat_setup, protected_setup  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def managed(monkeypatch):
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.find_spec", lambda package: object() if package == "openai" else None)
    rows = [
        {"source_id": "acct-a", "driver": "openai_api", "model": "same", "name": "A same",
         "efforts": ["low"], "billing": "pay_per_use", "default": True},
        {"source_id": "acct-b", "driver": "openai_api", "model": "same", "name": "B same",
         "efforts": ["low"], "billing": "pay_per_use"},
    ]
    settings = override_settings(
        DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID="bigler-consult",
        DCM_AI_POLICY_ENVIRONMENT="staging",
        DCM_AI_POLICY_SOURCES={
            "acct-a": {"label": "Account A", "credential_setting": "ACCOUNT_A_KEY"},
            "acct-b": {"label": "Account B", "credential_setting": "ACCOUNT_B_KEY"},
        },
        ACCOUNT_A_KEY="a-secret", ACCOUNT_B_KEY="b-secret", OPENAI_API_KEY="legacy",
        DCM_ASSISTANT_CATALOGUE=rows,
    )
    with settings:
        apply_policy({
            "app_id": "bigler-consult", "environment": "staging", "revision": 1,
            "allowed": {"acct-a": ["same"], "acct-b": ["same"]},
            "standard": {"source_id": "acct-a", "model_id": "same"},
        })
        yield


def test_legacy_managed_policy_does_not_expose_private_sources(managed):
    from django_core_micha.assistant.views import CatalogueView, ChatListCreateView

    user = get_user_model().objects.create_user(username="managed")
    factory = APIRequestFactory()
    request = factory.get("/")
    force_authenticate(request, user=user)
    catalogue = CatalogueView.as_view()(request).data
    assert catalogue["entries"] == []
    assert catalogue["policy"] == {"revision": 1}
    assert catalogue["default"] is None
    request = factory.post("/", {"driver": "openai_api", "model": "same", "effort": "low", "source_id": "acct-b"},
                           format="json")
    force_authenticate(request, user=user)
    created = ChatListCreateView.as_view()(request)
    assert created.status_code == 503
    assert created.data["code"] == "not_configured"


def test_revoked_saved_selection_uses_the_new_standard(managed):
    from django_core_micha.assistant.turns import _start

    user = get_user_model().objects.create_user(username="managed-revocation")
    chat = AssistantChat.objects.create(owner=user, selected_driver="openai_api",
        selected_model="same", selected_effort="low", selected_source_id="acct-b")
    apply_policy({
        "app_id": "bigler-consult", "environment": "staging", "revision": 2,
        "allowed": {"acct-a": ["same"]},
        "standard": {"source_id": "acct-a", "model_id": "same"},
    })
    turn = _start(chat.pk, user.pk, "hello")
    assert turn.source_id == "acct-a"
    chat.refresh_from_db()
    assert chat.selected_source_id == "acct-a"


def test_managed_completion_uses_selected_account_and_respects_local_restriction(managed, monkeypatch):
    from django_core_micha.assistant import completion
    from django_core_micha.assistant.drivers.base import DriverError

    calls = []

    class FakeDriver:
        async def stream(self, **kwargs):
            calls.append((kwargs["source_id"], kwargs["credential"]))
            yield {"type": "delta", "text": "synthetic result"}

    monkeypatch.setattr(completion, "_make_driver", lambda *_: FakeDriver())
    user = get_user_model().objects.create_user(username="managed-completion")
    complete = async_to_sync(completion.acomplete)
    complete(user, prompt="synthetic", entry="acct-b:same")
    complete(user, prompt="synthetic")
    with override_settings(DCM_ASSISTANT_ENTRY_ALLOWED=lambda _user, row: row["source_id"] != "acct-b"):
        with pytest.raises(DriverError, match="invalid_selection"):
            complete(user, prompt="synthetic", entry="acct-b:same")
    assert calls == [("acct-b", "b-secret"), ("acct-a", "a-secret")]


def test_revocation_before_provider_dispatch_prevents_queued_source_call(managed, monkeypatch):
    from unittest.mock import AsyncMock, Mock

    from django_core_micha.assistant import turns
    from django_core_micha.assistant.drivers.base import DriverError

    user = get_user_model().objects.create_user(username="managed-queued")
    chat = AssistantChat.objects.create(owner=user, selected_driver="openai_api", selected_model="same",
                                        selected_effort="low", selected_source_id="acct-b")

    def revoke(*_args, **_kwargs):
        apply_policy({"app_id": "bigler-consult", "environment": "staging", "revision": 2,
                      "allowed": {"acct-a": ["same"]},
                      "standard": {"source_id": "acct-a", "model_id": "same"}})
        return None

    make_driver = Mock()
    monkeypatch.setattr(turns, "build_turn_context", revoke)
    monkeypatch.setattr(turns, "_make_driver", make_driver)
    with pytest.raises(DriverError, match="unavailable"):
        async_to_sync(turns.run_turn)(chat, user, "synthetic", AsyncMock())
    make_driver.assert_not_called()
    assert chat.turns.get().error_code == "unavailable"


def test_group_catalogue_binds_actor_project_revision_and_current_capability(monkeypatch):
    from types import SimpleNamespace
    from django_core_micha.ai_policy import group_selection
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking

    user = get_user_model().objects.create_user(username="selection-actor")
    other = get_user_model().objects.create_user(username="other-selection-actor")
    family = {"provider": "openai", "family": "sol", "source_id": "paid",
              "model_id": "synthetic", "capabilities": ["chat"], "efforts": ["low"]}
    group = {"allowed": {"paid": ["synthetic"]},
             "standard": {"source_id": "paid", "model_id": "synthetic"},
             "masking": {"paid": {"route": "openai_api", "mode": "standard"}},
             "families": [family], "verified_execution": [], "claude_subscription": False}
    state = SimpleNamespace(pk=1, app_id="synthetic-app", environment="staging", revision=5,
                            access={"user": group, "operator": group})
    billing = SimpleNamespace(group="user")
    monkeypatch.setattr(group_selection, "current_policy", lambda: state)
    monkeypatch.setattr("django_core_micha.billing.effective.resolve_effective_billing", lambda **_: billing)
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.source_available", lambda row: True)
    monkeypatch.setattr(group_selection, "source_available", lambda row: True)
    capability = MaskingCapability(1, "synthetic-app", "staging", {"chat": WorkloadMasking(ready=True)})
    with override_settings(DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID="synthetic-app",
            DCM_BILLING_APP="synthetic-app", DCM_AI_POLICY_ENVIRONMENT="staging",
            DCM_AI_POLICY_SOURCES={"paid": {"driver": "openai_api"}},
            DCM_ASSISTANT_SCOPE_PERMISSION=lambda user, scope: scope in ("one", "two"),
            DCM_ASSISTANT_MASKING_CONTRACT="modes", DCM_ASSISTANT_MASKING_CAPABILITY=capability):
        issue = lambda project: group_selection.group_entries(user, project=project, refresh=False)
        rows = issue("one")
        assert len(rows) == 1 and rows[0]["is_default"]
        key = rows[0]["entry_id"]
        assert key != "openai:sol" and issue("two")[0]["entry_id"] != key
        assert group_selection.resolve_group_selection(user, project="one", entry=key,
            revision=5, effort="low", refresh=False)["source_id"] == "paid"
        for kwargs in ({"project": "two", "entry": key, "revision": 5},
                       {"project": "one", "entry": "openai:sol", "revision": 5},
                       {"project": "one", "entry": key, "revision": 4},
                       {"project": "one", "entry": key, "revision": 5, "effort": "high"}):
            with pytest.raises(ValueError, match="invalid_selection"):
                group_selection.resolve_group_selection(user, refresh=False, **kwargs)
        with pytest.raises(ValueError, match="invalid_selection"):
            group_selection.resolve_group_selection(other, project="one", entry=key, revision=5, refresh=False)
        billing.group = "operator"
        assert issue("one")[0]["entry_id"] != key
        state.revision = 6
        with pytest.raises(ValueError, match="invalid_selection"):
            group_selection.resolve_group_selection(user, project="one", entry=key, revision=5, refresh=False)
        with override_settings(DCM_ASSISTANT_MASKING_CAPABILITY=None):
            assert issue("one") == []


def test_group_catalogue_separates_funding_routes_and_rechecks_grant(monkeypatch):
    from types import SimpleNamespace
    from django_core_micha.ai_policy import group_selection
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking

    user = get_user_model().objects.create_user(username="route-actor")
    family = {"provider": "claude", "family": "sonnet", "source_id": "api",
              "model_id": "synthetic", "capabilities": ["chat"], "efforts": ["low"]}
    group = {"allowed": {"api": ["synthetic"]},
             "standard": {"source_id": "api", "model_id": "synthetic"},
             "masking": {"api": {"route": "anthropic_api", "mode": "standard"},
                         "cli": {"route": "claude_subscription", "mode": "standard"}},
             "families": [family], "verified_execution": [], "claude_subscription": False}
    state = SimpleNamespace(pk=1, app_id="app", environment="staging", revision=9,
                            access={"operator": group})
    chat = SimpleNamespace(scope="project", owner_id=user.pk)
    cli = {"provider": "claude", "family": "sonnet", "source_id": "cli", "driver": "claude_cli",
           "model": "synthetic-cli", "capabilities": ["chat"], "efforts": ["low"]}
    grant = SimpleNamespace(revision="9")
    monkeypatch.setattr(group_selection, "current_policy", lambda: state)
    monkeypatch.setattr("django_core_micha.billing.effective.resolve_effective_billing",
                        lambda **_: SimpleNamespace(group="operator"))
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.source_available", lambda row: True)
    monkeypatch.setattr(group_selection, "source_available", lambda row: True)
    monkeypatch.setattr("django_core_micha.assistant.operator_route.operator_resolution",
                        lambda *args, **kwargs: (SimpleNamespace(driver="claude_cli", row=cli), grant))
    monkeypatch.setattr("django_core_micha.assistant.subscription_route.check_subscription_evidence",
                        lambda *args: "grant-1")
    capability = MaskingCapability(1, "app", "staging", {"chat": WorkloadMasking(
        ready=True, routes=("anthropic_api", "claude_cli"), subscription_support=1)})
    with override_settings(DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID="app", DCM_BILLING_APP="app",
            DCM_AI_POLICY_ENVIRONMENT="staging", DCM_AI_POLICY_SOURCES={
                "api": {"driver": "anthropic_api"}, "cli": {"driver": "claude_cli"}},
            DCM_ASSISTANT_SCOPE_PERMISSION=lambda *_: True, DCM_ASSISTANT_MASKING_CONTRACT="modes",
            DCM_ASSISTANT_MASKING_CAPABILITY=capability):
        rows = group_selection.group_entries(user, project="project", chat=chat, refresh=False)
        assert {row["route_label"] for row in rows} == {"Anthropic API", "Claude-Abo"}
        api, subscription = (next(row for row in rows if row["source_id"] == source)
                             for source in ("api", "cli"))
        assert api["entry_id"] != subscription["entry_id"]
        monkeypatch.setattr("django_core_micha.assistant.operator_route.operator_resolution",
                            lambda *args, **kwargs: (None, None))
        with pytest.raises(ValueError, match="invalid_selection"):
            group_selection.resolve_group_selection(user, project="project", chat=chat,
                entry=subscription["entry_id"], revision=9, refresh=False)
        assert group_selection.resolve_group_selection(user, project="project", chat=chat,
            entry=api["entry_id"], revision=9, refresh=False)["driver"] == "anthropic_api"


def test_credentialless_cli_availability_requires_local_binary(monkeypatch, settings):
    from django_core_micha.ai_policy import resolver
    settings.DCM_AI_POLICY_ENABLED = True
    settings.DCM_AI_POLICY_SOURCES = {"cli": {"driver": "claude_cli"}}
    monkeypatch.setattr(resolver, "which", lambda name: "/synthetic/claude")
    row = {"source_id": "cli", "driver": "claude_cli"}
    assert not resolver.source_available(row)
    row["grant_revision"] = "7"
    assert resolver.source_available(row)
    monkeypatch.setattr(resolver, "which", lambda name: None)
    assert not resolver.source_available(row)


@pytest.mark.parametrize("app", ["synthetic-one", "synthetic-two"])
@pytest.mark.parametrize("chat_granted,completion_granted", [(False, False), (True, False), (False, True), (True, True)])
def test_v2_subscription_workloads_are_independent(monkeypatch, selected, app, chat_granted, completion_granted):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from django_core_micha.ai_policy import group_selection
    from django_core_micha.assistant import completion, group_chat_selection, turns
    from django_core_micha.assistant.disclosure import ProtectedPayload
    from django_core_micha.assistant.drivers.base import DriverError
    from django_core_micha.assistant.masking_modes import MaskingCapability, WorkloadMasking
    from django_core_micha.assistant.subscription_route import SubscriptionEvidence
    from django_core_micha.assistant.tests.test_protected_input import emit

    user = get_user_model().objects.create_user(username=f"{app}-{chat_granted}-{completion_granted}")
    chat = AssistantChat.objects.create(owner=user, scope="personal")
    family = {"provider": "claude", "family": "sonnet", "source_id": "api", "model_id": "same",
              "capabilities": ["chat", "completion"], "efforts": ["low"]}
    grants = {"chat": {"source_id": "cli", "model_id": "same", "allowed": ["same"], "mode": "standard"} if chat_granted else False,
              "completion": {"source_id": "cli", "model_id": "same", "mode": "context"} if completion_granted else False}
    group = {"allowed": {"api": ["same"]}, "standard": {"source_id": "api", "model_id": "same"},
             "masking": {"api": {"route": "anthropic_api", "mode": "standard"}},
             "families": [family], "verified_execution": [], "claude_subscription": grants}
    state = SimpleNamespace(pk=1, app_id=app, environment="staging", revision=9,
                            access={"contract_version": 2, "operator": group})
    rows = [{"provider": "claude", "family": "sonnet", "efforts": ["low"]},
            {"source_id": "cli", "driver": "claude_cli", "model": "same",
             "capabilities": ["chat", "completion"], "efforts": ["low"]}]
    monkeypatch.setattr(group_selection, "current_policy", lambda: state)
    monkeypatch.setattr(group_chat_selection, "current_policy", lambda: state)
    monkeypatch.setattr(group_selection, "refresh_policy", lambda: None)
    monkeypatch.setattr(group_chat_selection, "refresh_policy", lambda: None)
    monkeypatch.setattr(turns, "refresh_policy", lambda: None)
    monkeypatch.setattr(group_chat_selection, "entries", lambda: rows)
    monkeypatch.setattr("django_core_micha.assistant.catalogue.source_available", lambda row: True)
    monkeypatch.setattr(completion, "entries", lambda: rows)
    monkeypatch.setattr("django_core_micha.billing.effective.resolve_effective_billing", lambda **_: SimpleNamespace(group="operator"))
    monkeypatch.setattr(group_selection, "source_available", lambda row: True)
    monkeypatch.setattr("django_core_micha.ai_policy.resolver.source_available", lambda row: True)
    capability = MaskingCapability(1, app, "staging", {
        "chat": WorkloadMasking(ready=True, routes=("anthropic_api", "claude_cli"), subscription_support=1),
        "completion": WorkloadMasking(ready=True, mode="standard", exclusions_reviewed=True,
            routes=("anthropic_api", "claude_cli"), route_modes=(("claude_cli", "context"),), subscription_support=1)})
    def evidence(actor, workload, current_chat):
        return SubscriptionEvidence(actor.pk, workload, "local-1", operator=True,
                                    personal_workspace_owner_id=actor.pk,
                                    chat_id=current_chat.pk if current_chat else None)
    with override_settings(DCM_AI_POLICY_ENABLED=True, DCM_AI_POLICY_APP_ID=app, DCM_BILLING_APP=app,
            DCM_AI_POLICY_ENVIRONMENT="staging", DCM_AI_POLICY_SOURCES={"api": {"driver": "anthropic_api", "credential_setting": "SYNTHETIC_KEY"},
            "cli": {"driver": "claude_cli"}}, DCM_ASSISTANT_SCOPE_PERMISSION=lambda *_: True,
            SYNTHETIC_KEY="synthetic",
            DCM_ASSISTANT_PROTECTED_INPUT=lambda *_: None,
            DCM_ASSISTANT_MASKING_CONTRACT="modes", DCM_ASSISTANT_MASKING_CAPABILITY=capability,
            DCM_ASSISTANT_SUBSCRIPTION_EVIDENCE=evidence):
        def issue(workload):
            return group_selection.group_entries(user, project="personal", workload=workload,
                chat=chat if workload == "chat" else None, rows=rows, refresh=False)
        for workload, allowed in (("chat", chat_granted), ("completion", completion_granted)):
            issued = issue(workload)
            cli = [row for row in issued if row["driver"] == "claude_cli"]
            assert bool(cli) is allowed
            if cli:
                assert cli[0]["model"] == "same" and cli[0]["is_default"]
                assert cli[0]["masking_mode"] == ("standard" if workload == "chat" else "context")
                grants[workload] = False
                with pytest.raises(ValueError, match="invalid_selection"):
                    group_selection.resolve_group_selection(user, project="personal", workload=workload,
                        chat=chat if workload == "chat" else None, rows=rows, entry=cli[0]["entry_id"],
                        revision=9, refresh=False)
                grants[workload] = {"source_id": "cli", "model_id": "same", "mode": "standard" if workload == "chat" else "context",
                                    **({"allowed": ["same"]} if workload == "chat" else {})}
        for contract in ("legacy", "field_selection"):
            with override_settings(DCM_ASSISTANT_MASKING_CONTRACT=contract):
                assert all(row["driver"] != "claude_cli" for row in issue("chat") + issue("completion"))

        calls = []
        debit = Mock()
        failure = [None]
        revoke_at_callback = [False]
        authorization = []

        class FakeDriver:
            def __init__(self, route):
                self.route = route

            async def stream(self, **kwargs):
                calls.append((self.route, kwargs))
                if self.route == "claude_cli":
                    assert kwargs["disclosure"].mode() == ("context" if kwargs.get("billing_purpose") == "completion" else "standard")
                    if revoke_at_callback[0]:
                        grants[revoke_at_callback[0]] = False
                    allowed = await kwargs["authorize"]()
                    authorization.append(allowed)
                    if not allowed:
                        raise DriverError("invalid_selection")
                if failure[0]:
                    raise DriverError(failure[0])
                yield {"type": "delta", "text": "answer"}
                yield {"type": "usage", "input_tokens": 1, "output_tokens": 1}

        monkeypatch.setattr(completion, "_make_driver", lambda route, _: FakeDriver(route))
        monkeypatch.setattr(turns, "_make_driver", lambda route, _: FakeDriver(route))
        monkeypatch.setattr("django_core_micha.billing.services.require_ai_usage_adapter", lambda *args: None)
        monkeypatch.setattr("django_core_micha.billing.services.record_ai_call", debit)

        def dispatch(workload, row, target_chat):
            if workload == "completion":
                return async_to_sync(completion.acomplete)(user, project="personal", entry=row["entry_id"],
                    policy_revision=9, effort="low", prompt=ProtectedPayload(
                        "test-source", "release", "v1", {"selected": "Synthetic Alice"}, {}))
            return async_to_sync(turns.run_turn)(target_chat, user, "synthetic", emit,
                selection={"entry": row["entry_id"], "policy_revision": 9, "effort": "low"})

        for workload, granted in (("chat", chat_granted), ("completion", completion_granted)):
            for route in ("anthropic_api", "claude_cli"):
                if route == "claude_cli" and not granted:
                    continue
                target = AssistantChat.objects.create(owner=user, scope="personal") if workload == "chat" else None
                candidates = group_selection.group_entries(user, project="personal", workload=workload,
                    chat=target, rows=rows, refresh=False)
                row = next(item for item in candidates if item["driver"] == route)
                assert row["masking_mode"] == ("context" if route == "claude_cli" and workload == "completion" else "standard")
                before_calls, before_debits = len(calls), debit.call_count
                dispatch(workload, row, target)
                assert [call[0] for call in calls[before_calls:]] == [route]
                if route == "anthropic_api":
                    assert debit.call_count == before_debits + 1
                if route == "claude_cli":
                    assert debit.call_count == before_debits
                    for error in ("quota_exceeded", "timeout"):
                        failure[0] = error
                        target = AssistantChat.objects.create(owner=user, scope="personal") if workload == "chat" else None
                        before_calls = len(calls)
                        with pytest.raises(DriverError):
                            dispatch(workload, row, target)
                        assert [call[0] for call in calls[before_calls:]] == ["claude_cli"]
                        assert debit.call_count == before_debits
                    failure[0] = None
                    revoke_at_callback[0] = workload
                    before_calls = len(calls)
                    target = AssistantChat.objects.create(owner=user, scope="personal") if workload == "chat" else None
                    with pytest.raises(DriverError):
                        dispatch(workload, row, target)
                    assert [call[0] for call in calls[before_calls:]] == ["claude_cli"]
                    assert authorization[-1] is False
                    assert debit.call_count == before_debits
                    revoke_at_callback[0] = False
