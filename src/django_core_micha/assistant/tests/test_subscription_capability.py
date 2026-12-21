"""T1: Claude subscription route capability and per-call evidence. Synthetic data only."""
from types import SimpleNamespace as NS

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model

from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.masking_modes import WorkloadMasking, masking_capability_report
from django_core_micha.assistant.models import AssistantChat
from django_core_micha.assistant.subscription_route import REVISION, SubscriptionGuard, check_subscription_evidence
from django_core_micha.assistant.tests.subscription_support import Switch, cli_ready, declare, store_state

from .release_support import superuser

pytestmark = pytest.mark.django_db
API = ("openai_api", "anthropic_api")


def report(workload, route):
    return masking_capability_report(workload, route)


def reasons(workload):
    return {route: report(workload, route)["reason"] for route in (*API, "claude_cli")}


@pytest.mark.parametrize("workload", ["chat", "completion"])
def test_declaration_without_routes_never_gains_the_subscription_route(settings, workload):
    # A PRIV-13 declaration: no routes, no subscription fields.
    declare(settings, {workload: WorkloadMasking(True, "standard", True)})
    assert reasons(workload) == {"openai_api": None, "anthropic_api": None, "claude_cli": "route_unsupported"}
    declare(settings, {workload: WorkloadMasking(True, "standard", True, None, (), 1)})
    assert report(workload, "claude_cli")["reason"] == "route_unsupported"


@pytest.mark.parametrize("workload", ["chat", "completion"])
def test_explicit_api_routes_do_not_grant_the_subscription_route(settings, workload):
    declare(settings, {workload: WorkloadMasking(True, "standard", True, API, (), 1)})
    assert report(workload, "claude_cli")["reason"] == "route_unsupported"
    assert report(workload, "anthropic_api")["ready"] is True


@pytest.mark.parametrize("support,reason", [(0, "subscription_unsupported"), (2, "subscription_unsupported"),
                                            (1, None), ("1", "capability_invalid"), (True, "capability_invalid")])
def test_subscription_route_needs_explicit_versioned_support(settings, support, reason):
    declare(settings, {"chat": WorkloadMasking(True, "standard", True, ("claude_cli",), (), support)})
    assert report("chat", "claude_cli")["reason"] == reason


@pytest.mark.parametrize("chat,completion", [(True, False), (False, True), (True, True), (False, False)])
def test_chat_and_completion_are_enabled_independently(settings, chat, completion):
    workloads = {}
    if chat:
        workloads["chat"] = cli_ready()
    if completion:
        workloads["completion"] = cli_ready()
    declare(settings, workloads)
    assert report("chat", "claude_cli")["ready"] is chat
    assert report("completion", "claude_cli")["ready"] is completion
    assert report("chat", "claude_cli")["grant_required"] is True
    assert "grant_required" not in report("chat", "openai_api")


def test_not_ready_and_other_target_refuse(settings):
    declare(settings, {"chat": WorkloadMasking(False, "standard", True, ("claude_cli",), (), 1)})
    assert report("chat", "claude_cli")["reason"] == "not_ready"
    declare(settings, {"chat": cli_ready()})
    settings.DCM_AI_POLICY_ENVIRONMENT = "elsewhere"
    assert report("chat", "claude_cli")["reason"] == "target_mismatch"
    declare(settings, {"chat": cli_ready()}, contract="field_selection")
    assert report("chat", "claude_cli")["reason"] == "contract_not_modes"


def test_paid_and_subscription_modes_are_independent_on_one_workload(settings):
    declare(settings, {"chat": WorkloadMasking(True, "standard", True, (*API, "claude_cli"),
                                               (("claude_cli", "context"),), 1)})
    assert report("chat", "anthropic_api")["mode"] == "standard"
    assert report("chat", "openai_api")["mode"] == "standard"
    assert report("chat", "claude_cli")["mode"] == "context"
    declare(settings, {"chat": WorkloadMasking(True, "context", True, (*API, "claude_cli"),
                                               (("claude_cli", "standard"),), 1)})
    assert (report("chat", "anthropic_api")["mode"], report("chat", "claude_cli")["mode"]) == ("context", "standard")


@pytest.mark.parametrize("route_modes", [
    (("claude_cli", "other"),), (("claude_cli", "standard"), ("claude_cli", "context")), (("mcp", "standard"),),
    (("openai_api", "standard"),), "claude_cli", (("claude_cli",),), [("claude_cli", "standard")]])
def test_invalid_route_modes_make_the_declaration_unusable(settings, route_modes):
    declare(settings, {"chat": WorkloadMasking(True, "standard", True, ("anthropic_api", "claude_cli"), route_modes, 1)})
    assert report("chat", "claude_cli")["reason"] == "capability_invalid"
    assert report("chat", "anthropic_api")["reason"] == "capability_invalid"


def test_route_modes_cannot_name_a_route_outside_implicit_routes(settings):
    declare(settings, {"chat": WorkloadMasking(True, "standard", True, None, (("claude_cli", "standard"),), 1)})
    assert report("chat", "anthropic_api")["reason"] == "capability_invalid"


def test_completion_context_exists_only_on_the_subscription_route(settings):
    declare(settings, {"completion": WorkloadMasking(True, "context", True, (*API, "claude_cli"), (), 1)})
    assert report("completion", "anthropic_api")["reason"] == "mode_unsupported"
    assert report("completion", "claude_cli") ["mode"] == "context"
    declare(settings, {"completion": WorkloadMasking(True, "context", False, ("claude_cli",), (), 1)})
    assert report("completion", "claude_cli")["reason"] == "exclusions_unreviewed"
    declare(settings, {"completion": WorkloadMasking(True, "standard", True, (*API, "claude_cli"),
                                                     (("anthropic_api", "context"),), 1)})
    assert report("completion", "anthropic_api")["reason"] == "mode_unsupported"


def test_mcp_declarations_are_unchanged(settings):
    declare(settings, {"mcp": WorkloadMasking(True, "context", True)})
    assert report("mcp", "mcp")["mode"] == "context"
    assert report("mcp", "claude_cli")["reason"] == "route_unsupported"


# ---- per-call evidence: a fresh re-read of the account, the chat and the route rule ---------------------------------

@pytest.fixture
def actor(settings):
    store_state(settings)  # the operator subscription switch is on
    user = superuser("operator-a")
    other = get_user_model().objects.create_user(username="operator-b", password="pw")
    chat = AssistantChat.objects.create(owner=user)
    return NS(user=user, other=other, chat=chat, switch=Switch(settings))


def refuses(user, workload, chat=None):
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        check_subscription_evidence(user, workload, chat)


def test_evidence_is_accepted_for_chat_and_completion(actor):
    assert check_subscription_evidence(actor.user, "chat", actor.chat) == REVISION
    assert check_subscription_evidence(actor.user, "completion") == REVISION


def test_a_chat_needs_its_object_and_a_completion_has_none(actor):
    refuses(actor.user, "chat", None)
    refuses(actor.user, "completion", actor.chat)
    refuses(actor.user, "unknown")


def test_team_shared_and_foreign_chats_are_refused(actor, settings):
    foreign = AssistantChat.objects.create(owner=actor.other)
    refuses(actor.user, "chat", foreign)
    shared = AssistantChat.objects.create(owner=actor.user, scope="team-room")
    settings.DCM_ASSISTANT_SHARED_SCOPE = lambda scope: scope == "team-room"
    refuses(actor.user, "chat", shared)
    plain = AssistantChat.objects.create(owner=actor.user, scope="private-room")
    assert check_subscription_evidence(actor.user, "chat", plain) == REVISION


def test_staff_flag_and_unauthenticated_callers_grant_nothing(actor):
    type(actor.other).objects.filter(pk=actor.other.pk).update(is_staff=True)
    actor.other.refresh_from_db()
    refuses(actor.other, "completion")
    refuses(None, "completion")
    refuses(NS(pk=None), "completion")
    refuses(NS(pk=actor.user.pk, is_authenticated=False), "completion")
    type(actor.user).objects.filter(pk=actor.user.pk).update(is_active=False)
    refuses(actor.user, "completion")


def test_a_caller_without_authentication_state_is_not_authenticated(actor):
    # An object that merely carries the right attributes proves nothing.
    refuses(NS(pk=actor.user.pk), "completion")
    refuses(NS(pk=actor.user.pk, is_active=True), "completion")
    refuses(NS(pk=actor.user.pk, is_authenticated=True), "completion")
    refuses(NS(pk=actor.user.pk, is_active=True, is_authenticated=True, is_superuser=True), "completion")
    assert check_subscription_evidence(actor.user, "completion") == REVISION


def test_a_transfer_or_shared_scope_during_the_call_ends_the_grant(actor, settings):
    guard = SubscriptionGuard(actor.user, "chat", actor.chat, check_subscription_evidence(actor.user, "chat", actor.chat))
    assert async_to_sync(guard.ok)() is True
    settings.DCM_ASSISTANT_SHARED_SCOPE = lambda scope: scope == "team-room"
    AssistantChat.objects.filter(pk=actor.chat.pk).update(scope="team-room")
    assert async_to_sync(guard.ok)() is False
    AssistantChat.objects.filter(pk=actor.chat.pk).update(scope="", owner=actor.other)
    assert async_to_sync(guard.ok)() is False
    AssistantChat.objects.filter(pk=actor.chat.pk).delete()
    assert async_to_sync(guard.ok)() is False


@pytest.mark.parametrize("change", ["deactivated", "superuser_flag_lost", "switch_off"])
def test_a_change_during_the_call_ends_the_grant(actor, change):
    guard = SubscriptionGuard(actor.user, "completion", None, check_subscription_evidence(actor.user, "completion"))
    async_to_sync(guard.recheck)()
    assert async_to_sync(guard.ok)() is True
    if change == "deactivated":
        type(actor.user).objects.filter(pk=actor.user.pk).update(is_active=False)
    elif change == "superuser_flag_lost":
        type(actor.user).objects.filter(pk=actor.user.pk).update(is_superuser=False)
    else:
        actor.switch.off()
    assert actor.user.is_active is True and actor.user.is_superuser is True  # the in-memory user is stale
    with pytest.raises(DriverError, match="protected_content_unavailable"):
        async_to_sync(guard.recheck)()
    assert async_to_sync(guard.ok)() is False


def test_the_guard_is_open_again_once_the_switch_is_back_on(actor):
    guard = SubscriptionGuard(actor.user, "completion", None, check_subscription_evidence(actor.user, "completion"))
    actor.switch.off()
    assert async_to_sync(guard.ok)() is False
    actor.switch.on()
    assert async_to_sync(guard.ok)() is True
