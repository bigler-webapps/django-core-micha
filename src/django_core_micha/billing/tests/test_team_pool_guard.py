"""Which tokens ``ai_guard`` charges for a call in a project, and that ``team/sources/`` names the same."""
import pytest
from django.test import Client

from django_core_micha.ai_policy.ai_guard import AIUsageDenied, release, reserve, settle
from django_core_micha.ai_policy.groups import set_group
from django_core_micha.ai_policy.models import AIGuardReservation
from django_core_micha.billing.models import TokenEntry
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import debit_tokens, grant_tokens, token_balance
from django_core_micha.billing.team_service import bind, dissolve, leave, remove_member
from django_core_micha.billing.tests.purchase_support import (
    PREFIX, TEAM_CATALOGUE, setup_central, use_billing_urls,
)
from django_core_micha.billing.tests.team_support import join, paid_team, person

pytestmark = pytest.mark.django_db

# 6 tokens at the test price card; the pool of a new team holds 1000.
CALL = {"model": "m-std", "max_input_tokens": 1000, "max_output_tokens": 1000}
USAGE = {"input_tokens": 1000, "output_tokens": 1000}
PROJECT = "project-1"


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    use_billing_urls(settings)
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


@pytest.fixture
def team(central):
    team = paid_team(central, person("payer"))
    bind(team, team.payer, PROJECT)
    return team


@pytest.fixture
def member(team):
    user = person("member")
    join(team, user)
    return user


def admit(user, reference, project=PROJECT):
    return reserve(user, reference=reference, purpose="chat", team=project, **CALL)


def fund(user, amount=100):
    grant_tokens(user, amount, reference=f"own-{user.pk}", purpose="test")


def leave_in_pool(team, amount):
    debit_tokens(team, token_balance(team) - amount, purpose="use", reference="drain")


def payment(row):
    return row.mode, row.pool_team_id, row.pool_fallback


def pool_debits(team):
    return list(TokenEntry.objects.filter(account__team=team, kind="debit", reference__startswith="ai-guard:")
                .values_list("reference", "amount"))


def test_a_member_in_a_bound_project_holds_and_pays_from_the_pool(team, member):
    fund(member)
    leave_in_pool(team, 6)
    row = admit(member, "a")
    assert payment(row) == ("pool", team.pk, False) and row.reserved_tokens == 6
    assert token_balance(team) == 6
    assert payment(admit(member, "b")) == ("tokens", None, True)  # the open hold leaves the pool nothing

    settled = settle("a", **USAGE)
    assert settle("a", **USAGE).pk == settled.pk
    assert (settled.tokens_debited, settled.overrun_tokens) == (6, 0)
    assert (token_balance(team), token_balance(member)) == (0, 100)
    assert pool_debits(team) == [("ai-guard:a", -6)]


def test_an_exhausted_pool_falls_back_to_own_tokens_and_then_denies(team, member):
    leave_in_pool(team, 0)
    with pytest.raises(AIUsageDenied) as denied:
        admit(member, "none")
    assert denied.value.code == "insufficient_tokens"
    assert not AIGuardReservation.objects.exists()

    fund(member)
    row = admit(member, "own")
    assert payment(row) == ("tokens", None, True)
    settle("own", **USAGE)
    assert token_balance(member) == 94


def test_one_call_is_never_split_between_pool_and_own_tokens(team, member):
    fund(member)
    leave_in_pool(team, 4)
    assert payment(admit(member, "larger")) == ("tokens", None, True)
    settle("larger", **USAGE)
    assert (token_balance(team), token_balance(member)) == (4, 94)


def test_a_pool_call_above_the_pool_balance_records_the_shortfall(team, member):
    fund(member)
    leave_in_pool(team, 6)
    admit(member, "big")
    row = settle("big", input_tokens=5000, output_tokens=5000)  # 30 tokens due
    assert (row.tokens_due, row.tokens_debited, row.overrun_tokens) == (30, 6, 24)
    assert (token_balance(team), token_balance(member)) == (0, 100)


def test_release_frees_a_pool_hold(team, member):
    leave_in_pool(team, 6)
    admit(member, "held")
    with pytest.raises(AIUsageDenied):
        admit(member, "blocked")
    assert release("held", reason="nothing reached the provider").status == "released"
    assert payment(admit(member, "next")) == ("pool", team.pk, False)
    assert token_balance(team) == 6


@pytest.mark.parametrize("end", ["left", "removed"])
def test_a_former_member_pays_own_tokens_and_leaves_the_pool_alone(team, member, end):
    fund(member)
    if end == "left":
        leave(member)
    else:
        remove_member(team, team.payer, member.pk)
    assert payment(admit(member, "after")) == ("tokens", None, False)
    settle("after", **USAGE)
    assert (token_balance(team), token_balance(member)) == (1000, 94)
    assert not pool_debits(team)


@pytest.mark.parametrize("end", ["member_left", "team_dissolved"])
def test_a_pool_call_settles_against_its_pool_after_the_membership_ended(team, member, end):
    admit(member, "late")
    if end == "member_left":
        leave(member)
    else:
        dissolve(team)
    row = settle("late", **USAGE)
    assert (row.tokens_debited, token_balance(team)) == (6, 994)


@pytest.mark.parametrize("gone", ["pool_emptied", "team_missing"])
def test_settling_against_a_gone_pool_debits_nothing(central, team, member, gone):
    admit(member, "gone")
    if gone == "pool_emptied":
        central.purchases = [dict(central.purchases[0], status="ended")]
        sync_purchases()
    else:
        AIGuardReservation.objects.filter(reference="gone").update(pool_team_id=team.pk + 1000)
    row = settle("gone", **USAGE)
    assert (row.status, row.tokens_debited, row.overrun_tokens) == ("settled", 0, 6)
    assert not pool_debits(team)


def test_a_reference_is_bound_to_its_project(team, member):
    first = admit(member, "same")
    assert admit(member, "same").pk == first.pk
    with pytest.raises(ValueError, match="ai_guard_reference_reused"):
        admit(member, "same", "project-2")


def sources(user, project):
    client = Client()
    client.force_login(user)
    return client.get(f"{PREFIX}team/sources/?projects={project}").json()["sources"][project]


CHARGED = {"pool": "team_pool", "tokens": "own_tokens", "free": "own_account"}


@pytest.mark.parametrize("case,source,fallback", [
    ("member_bound", "team_pool", False), ("member_elsewhere", "own_tokens", False),
    ("member_empty_pool", "own_tokens", True), ("outsider_bound", "own_tokens", False),
    ("privileged_bound", "own_account", False),
])
def test_the_named_source_is_the_one_charged(team, member, case, source, fallback):
    user, project = member, PROJECT
    if case == "member_elsewhere":
        project = "project-2"
    elif case == "member_empty_pool":
        leave_in_pool(team, 0)
    elif case == "outsider_bound":
        user = person("outsider")
    elif case == "privileged_bound":
        set_group(member, "privileged")
    fund(user)
    pool = token_balance(team)

    named = sources(user, project)
    row = admit(user, case, project)
    balance = {"team_pool": pool, "own_tokens": 100, "own_account": None}[source]
    assert named == {"source": source, "balance": balance}
    assert (CHARGED[row.mode], row.pool_fallback) == (source, fallback)

    settle(case, **USAGE)
    assert token_balance(team) == pool - (6 if source == "team_pool" else 0)
    assert token_balance(user) == 100 - (6 if source == "own_tokens" else 0)
