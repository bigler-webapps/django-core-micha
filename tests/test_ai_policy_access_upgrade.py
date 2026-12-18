"""In-place upgrade of a stored Access contract v1 policy to the v2 content of the same revision."""

from copy import deepcopy
from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils import timezone

from django_core_micha.ai_policy.access_upgrade import upgrade_allowed
from django_core_micha.ai_policy.models import AIModelPolicy
from django_core_micha.ai_policy.policy import PolicyError, apply_policy, refresh_policy, validate_policy
from tests.test_ai_policy import managed_settings  # noqa: F401  (shared fixture)

pytestmark = pytest.mark.django_db

SOURCES = {
    "acct-a": {"driver": "openai_api", "label": "Account A", "credential_setting": "ACCOUNT_A_KEY"},
    "sub": {"driver": "claude_cli"},
    "sub2": {"driver": "claude_cli"},
}
GROUPS = ("user", "privileged", "operator")
OPENAI_ROW = {"provider": "openai", "family": "sol", "source_id": "acct-a", "model_id": "same", "capabilities": ["chat"]}
CLAUDE_ROW = {"provider": "claude", "family": "opus", "source_id": "sub", "model_id": "opus-x", "capabilities": ["chat"]}
ROUTE = {"source_id": "sub", "provider": "claude", "family": "opus"}


@pytest.fixture
def upgrade_settings(managed_settings):  # noqa: F811
    with managed_settings, override_settings(DCM_AI_POLICY_SOURCES=SOURCES):
        yield


def _group(strip):
    """One access group; `strip` removes the route pair the way v2 delivery does."""
    return {
        "allowed": {"acct-a": ["same"]} if strip else {"acct-a": ["same"], "sub": ["opus-x"]},
        "standard": {"source_id": "acct-a", "model_id": "same"},
        "masking": {"acct-a": {"mode": "standard", "route": "openai_api"},
                    "sub": {"mode": "standard", "route": "claude_subscription" if strip else "claude_cli"}},
        "claude_subscription": False,
        "families": [deepcopy(OPENAI_ROW)] + ([] if strip else [deepcopy(CLAUDE_ROW)]),
        "verified_execution": [],
    }


def payload(revision=1, *, version=1, route="active", grant=("sub", "opus-x")):
    """Policy as delivered; route is the stored v1 route state: active, off or none."""
    strip = version == 2 and route == "active"
    value = {"app_id": "bigler-consult", "environment": "staging", "revision": revision,
             "allowed": {"acct-a": ["same"]} if strip else {"acct-a": ["same"], "sub": ["opus-x"]},
             "standard": {"source_id": "acct-a", "model_id": "same"},
             "families": [deepcopy(OPENAI_ROW)] + ([] if strip else [deepcopy(CLAUDE_ROW)]),
             "default_family": {"provider": "openai", "family": "sol"}}
    groups = {name: _group(strip) for name in GROUPS}
    if version == 1 and route != "none":
        value["operator_route"] = {"contract_version": 1, "route": dict(ROUTE) if route == "active" else None}
    if version == 2 and grant is not None:
        groups["operator"]["claude_subscription"] = {
            "chat": {"source_id": grant[0], "model_id": grant[1], "mode": "standard", "allowed": [grant[1]]},
            "completion": False}
    value["access"] = {"contract_version": version, **groups}
    return value


def snapshot():
    row = AIModelPolicy.objects.get()
    return (row.revision, row.access, row.operator_route, row.acknowledgement_binding, row.applied_at)


class Transport:
    def __init__(self, value):
        self.payload, self.calls = value, []

    def get(self):
        return self.payload

    def applied(self, revision, **kwargs):
        self.calls.append((revision, kwargs))


def masking_payload(revision):
    base = {"action": "mask", "restorable": False}
    return {"schema": 1, "revision": revision, "environment": "staging", "profiles": {
        "baseline": {"id": "baseline", "version": 1, "includes": [], "detectors": ["deterministic"],
                     "types": {k: dict(base) for k in ("birth_date", "iban", "bank_account_number", "card_number")},
                     "name_restoration": "none"},
        "context": {"id": "context", "version": 1, "includes": ["baseline"],
                    "detectors": ["deterministic", "local_context"],
                    "types": {k: dict(base) for k in ("person_name", "address", "phone", "email")},
                    "name_restoration": "none"}}}


def test_active_route_upgrade_is_reacknowledged_with_masking_revision(upgrade_settings, django_capture_on_commit_callbacks):
    transport = Transport(payload())
    with django_capture_on_commit_callbacks(execute=True):
        refresh_policy(transport=transport, force=True)
    assert transport.calls == [(1, {"operator_contract_version": 1})]
    transport.calls.clear()
    transport.payload = {**payload(version=2), "masking": masking_payload(3)}
    with django_capture_on_commit_callbacks(execute=True):
        refresh_policy(transport=transport, force=True)
    row = AIModelPolicy.objects.get()
    assert row.revision == 1 and row.access["contract_version"] == 2
    assert row.operator_route is None and row.acknowledgement_binding is None
    assert transport.calls == [(1, {"masking_revision": 3})]


@pytest.mark.parametrize("route", ["active", "off", "none"])
def test_v1_state_upgrades_once_to_equal_revision_v2(upgrade_settings, route):
    assert apply_policy(payload(route=route))
    before = timezone.now() - timedelta(days=1)
    AIModelPolicy.objects.update(acknowledgement_binding={"masking": None}, applied_at=before)
    assert apply_policy(payload(version=2, route=route)) is True
    row = AIModelPolicy.objects.get()
    assert row.access == validate_policy(payload(version=2, route=route)).access
    assert row.access["operator"]["claude_subscription"]["chat"]["model_id"] == "opus-x"
    assert row.operator_route is None and row.acknowledgement_binding is None
    assert row.applied_at > before and row.revision == 1
    after = snapshot()
    assert apply_policy(payload(version=2, route=route)) is False
    assert snapshot() == after


@pytest.mark.parametrize("route", ["active", "none"])
def test_no_downgrade_from_v2_at_equal_revision(upgrade_settings, route):
    assert apply_policy(payload(2, version=2, route="none"))
    before = snapshot()
    with pytest.raises(PolicyError, match="conflicting_revision"):
        apply_policy(payload(2, route=route))
    assert snapshot() == before
    assert apply_policy(payload(1, route=route)) is False
    assert snapshot() == before


@pytest.mark.parametrize("grant", [("sub2", "opus-x"), ("sub", "other-model"), None])
def test_route_inconsistent_with_chat_grant_conflicts(upgrade_settings, grant):
    assert apply_policy(payload())
    before = snapshot()
    with pytest.raises(PolicyError, match="conflicting_revision"):
        apply_policy(payload(version=2, grant=grant))
    assert snapshot() == before


@pytest.mark.parametrize("route", ["active", "none"])
@pytest.mark.parametrize("change", ["user", "privileged", "operator", "standard"])
def test_v2_differing_beyond_the_contract_change_conflicts(upgrade_settings, route, change):
    assert apply_policy(payload(route=route))
    before = snapshot()
    value = payload(version=2, route=route)
    if change == "standard":
        value["standard"] = {"source_id": "sub", "model_id": "opus-x"}
    else:
        value["access"][change]["masking"]["acct-a"]["mode"] = "context"
    # A v2 payload with the route pair stripped cannot name that pair as standard: refused before any apply.
    expected = "invalid_policy" if (route, change) == ("active", "standard") else "conflicting_revision"
    with pytest.raises(PolicyError, match=expected):
        apply_policy(value)
    assert snapshot() == before


def test_v2_top_level_differing_beyond_the_route_pair_conflicts(upgrade_settings):
    assert apply_policy(payload())
    before = snapshot()
    value = payload(version=2)
    proof = {"source_id": "acct-a", "model_id": "same", "driver": "openai_api",
             "tool_version": "code_interpreter", "evidence": "proof"}
    value["verified_execution"] = [proof]
    for name in GROUPS:
        value["access"][name]["verified_execution"] = [dict(proof)]
    with pytest.raises(PolicyError, match="conflicting_revision"):
        apply_policy(value)
    assert snapshot() == before


def test_v2_without_predecessor_or_at_higher_revision_applies(upgrade_settings):
    assert apply_policy(payload(version=2, route="none"))
    assert apply_policy(payload(2, version=2, route="none"))
    row = AIModelPolicy.objects.get()
    assert row.revision == 2 and row.access["contract_version"] == 2
    AIModelPolicy.objects.all().delete()
    assert apply_policy(payload(route="none"))
    assert apply_policy(payload(2, version=2, route="none"))
    assert AIModelPolicy.objects.get().access["contract_version"] == 2


@pytest.mark.parametrize("route", ["active", "off"])
def test_stored_v1_route_state_adopts_v2_at_higher_revision(upgrade_settings, route):
    assert apply_policy(payload(route=route))
    AIModelPolicy.objects.update(acknowledgement_binding={"masking": None})
    assert apply_policy(payload(2, version=2, route=route)) is True
    row = AIModelPolicy.objects.get()
    assert row.revision == 2 and row.access["contract_version"] == 2
    assert row.operator_route is None and row.acknowledgement_binding is None


def test_v1_without_route_keeps_the_operator_route_guard_at_higher_revision(upgrade_settings):
    assert apply_policy(payload(route="none"))
    assert apply_policy(payload(2, route="none"))
    assert AIModelPolicy.objects.get().revision == 2
    AIModelPolicy.objects.all().delete()
    assert apply_policy(payload())
    before = snapshot()
    with pytest.raises(PolicyError, match="invalid_operator_contract"):
        apply_policy(payload(2, route="none"))
    assert snapshot() == before


def _conflict_is_refused(value):
    before = snapshot()
    with pytest.raises(PolicyError, match="conflicting_revision"):
        apply_policy(value)
    assert snapshot() == before


@pytest.mark.parametrize("group", GROUPS)
def test_route_source_masking_mode_must_not_change(upgrade_settings, group):
    assert apply_policy(payload())
    value = payload(version=2)
    value["access"][group]["masking"]["sub"]["mode"] = "context"
    _conflict_is_refused(value)


def test_v2_still_listing_the_route_pair_in_one_group_conflicts(upgrade_settings):
    assert apply_policy(payload())
    value = payload(version=2)
    value["access"]["user"] = _group(False)
    _conflict_is_refused(value)


def test_v2_group_proof_beyond_the_route_pair_conflicts(upgrade_settings):
    assert apply_policy(payload())
    value = payload(version=2)
    value["access"]["user"]["verified_execution"] = [{
        "source_id": "acct-a", "model_id": "same", "driver": "openai_api",
        "tool_version": "code_interpreter", "evidence": "proof"}]
    _conflict_is_refused(value)


def test_stored_route_carrying_model_id_resolves_by_that_pair(upgrade_settings):
    value = payload()
    value["operator_route"] = {"contract_version": 2, "route": {**ROUTE, "model_id": "opus-x"}}
    assert apply_policy(value)
    assert apply_policy(payload(version=2)) is True
    assert AIModelPolicy.objects.get().access["contract_version"] == 2


class Received:
    """Stand-in for a validated policy: upgrade_allowed only reads as_dict()."""

    def __init__(self, state):
        self.state = state

    def as_dict(self):
        return self.state


def stored_and_received():
    return (deepcopy(validate_policy(payload()).as_dict()), deepcopy(validate_policy(payload(version=2)).as_dict()))


def _proof(model_id):
    return {"source_id": "sub", "model_id": model_id, "driver": "claude_cli", "tool_version": "x", "evidence": "e"}


def test_upgrade_allowed_accepts_the_plain_contract_change(upgrade_settings):
    old, new = stored_and_received()
    assert upgrade_allowed(old, Received(new)) is True


def test_upgrade_allowed_ignores_group_proofs_and_legacy_entries_of_the_pair(upgrade_settings):
    old, new = stored_and_received()
    old["access"]["user"]["verified_execution"] = [_proof("opus-x")]
    old["access"]["user"]["families"][0]["legacy"] = [{"source_id": "sub", "model_id": "opus-x"}]
    assert upgrade_allowed(old, Received(new)) is True


def test_upgrade_allowed_refuses_a_group_proof_of_the_pair_source_for_another_model(upgrade_settings):
    old, new = stored_and_received()
    new["access"]["user"]["verified_execution"] = [_proof("other-model")]
    assert upgrade_allowed(old, Received(new)) is False


def test_upgrade_allowed_refuses_a_stored_group_without_the_pair(upgrade_settings):
    old, new = stored_and_received()
    old["access"]["user"] = deepcopy(new["access"]["user"])
    assert upgrade_allowed(old, Received(new)) is False


def test_upgrade_allowed_refuses_a_different_default_family(upgrade_settings):
    old, new = stored_and_received()
    new["default_family"] = {"provider": "claude", "family": "opus"}
    assert upgrade_allowed(old, Received(new)) is False


def test_upgrade_allowed_refuses_a_received_top_level_still_listing_the_pair(upgrade_settings):
    old, new = stored_and_received()
    new["allowed"]["sub"] = ["opus-x"]
    assert upgrade_allowed(old, Received(new)) is False
    old, new = stored_and_received()
    new["families"].append(deepcopy(CLAUDE_ROW))
    assert upgrade_allowed(old, Received(new)) is False


def test_upgrade_allowed_fails_closed_when_the_stored_route_is_ambiguous(upgrade_settings):
    old, new = stored_and_received()
    old["families"].append({**deepcopy(CLAUDE_ROW), "model_id": "opus-y"})
    assert upgrade_allowed(old, Received(new)) is False
    old, new = stored_and_received()
    old["operator_route"]["route"]["family"] = "sonnet"
    assert upgrade_allowed(old, Received(new)) is False


def test_v1_behaviour_is_unchanged(upgrade_settings):
    assert apply_policy(payload())
    assert apply_policy(payload()) is False
    with pytest.raises(PolicyError, match="invalid_operator_contract"):
        apply_policy(payload(route="none"))
    with pytest.raises(PolicyError, match="conflicting_revision"):
        apply_policy(payload(route="off"))
    assert apply_policy(payload(2, route="off"))
    assert AIModelPolicy.objects.get().operator_route == {"contract_version": 1, "route": None}
