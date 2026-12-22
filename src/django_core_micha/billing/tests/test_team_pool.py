"""A team purchase: the team and its pool, their end, which tokens pay and who holds the features."""
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from django_core_micha.ai_policy.groups import set_group
from django_core_micha.billing.effective import resolve_effective_billing
from django_core_micha.billing.models import BillingTeam, TokenEntry
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import access_state, debit_tokens, token_balance
from django_core_micha.billing.team_service import (
    PayingSource, bind, invite, leave, paying_source, remove_member, team_name, team_of, unbind,
)
from django_core_micha.billing.tests.purchase_support import APP, TEAM_CATALOGUE, setup_central, travel
from django_core_micha.billing.tests.team_support import join, paid_team, person, team_purchase

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


def _removed(team):
    return list(TokenEntry.objects.filter(account__team=team, kind="expiry").values_list("amount", flat=True))


def test_a_team_purchase_creates_the_team_and_grants_the_pool_once_per_period(central):
    payer = person("payer")
    start = timezone.now() - timedelta(days=1)
    central.purchases = [team_purchase(payer, start=start)]
    sync_purchases()
    sync_purchases()
    team = BillingTeam.objects.get()
    assert (team.payer, team_of(payer), team_name(team)) == (payer, team, "Team plan")
    assert (token_balance(team), token_balance(payer)) == (1000, 0)
    debit_tokens(team, 100, purpose="use", reference="d-1")
    sync_purchases()  # neither granted again nor refilled
    assert token_balance(team) == 900

    next_start = start + timedelta(days=30)
    central.purchases = [team_purchase(payer, start=next_start)]
    sync_purchases()
    sync_purchases()
    grants = TokenEntry.objects.filter(account__team=team, kind="grant").order_by("expires_at")
    assert [(grant.amount, grant.expires_at) for grant in grants] == [
        (1000, next_start + timedelta(days=2)), (1000, next_start + timedelta(days=32))]
    assert BillingTeam.objects.count() == 1


@pytest.mark.parametrize("status", ["ended", "refunded"])
def test_the_end_of_the_purchase_empties_the_pool_and_dissolves_the_team(central, status):
    payer, member, waiting, other = (person(name) for name in ("payer", "member", "waiting", "other"))
    team = paid_team(central, payer)
    join(team, member)
    invite(team, payer, waiting.email)
    bind(team, payer, "project-1")
    debit_tokens(team, 100, purpose="use", reference="d-1")

    central.purchases = [dict(central.purchases[0], status=status)]
    sync_purchases()
    sync_purchases()

    team.refresh_from_db()
    assert team.dissolved_at is not None
    assert (token_balance(team), _removed(team)) == (0, [-900])
    assert (team_of(payer), team_of(member)) == (None, None)
    assert not team.members.exists() and not team.projects.exists()
    assert sorted(team.invitations.values_list("status", flat=True)) == ["accepted", "ended"]
    assert paying_source(member, "project-1") == PayingSource("own_tokens")

    next_team = paid_team(central, other, "team-2")
    join(next_team, member)
    assert team_of(member) == next_team


def test_the_expiry_run_removes_what_is_left_of_the_pool_after_the_period(central, monkeypatch):
    team = paid_team(central, person("payer"))
    debit_tokens(team, 100, purpose="use", reference="d-1")
    travel(monkeypatch, timedelta(days=32))
    call_command("billing_expire_tokens")
    assert (token_balance(team), _removed(team)) == (0, [-900])
    assert not TokenEntry.objects.filter(account__team=team, remaining__gt=0).exists()


def test_a_dissolved_team_is_never_revived_by_its_purchase(central):
    payer = person("payer")
    paid_team(central, payer)
    central.purchases = [dict(central.purchases[0], status="ended")]
    sync_purchases()
    central.purchases = [team_purchase(payer, start=timezone.now())]
    sync_purchases()
    assert BillingTeam.objects.count() == 1
    assert team_of(payer) is None
    assert token_balance(BillingTeam.objects.get()) == 0


def test_the_payer_of_a_new_team_leaves_the_team_they_were_a_member_of(central):
    first_payer, buyer = person("first"), person("buyer")
    first = paid_team(central, first_payer)
    join(first, buyer)
    second = paid_team(central, buyer, "team-2")
    assert team_of(buyer) == second
    assert not first.members.exists()


def test_only_a_member_in_a_bound_project_pays_from_the_pool(central):
    payer, member, outsider = person("payer"), person("member"), person("outsider")
    team = paid_team(central, payer)
    join(team, member)
    bind(team, payer, "project-1")
    bind(team, payer, "project-1")

    pool = PayingSource("team_pool", team)
    assert paying_source(member, "project-1") == pool
    assert paying_source(payer, "project-1") == pool
    assert paying_source(member, "project-2") == PayingSource("own_tokens")
    assert paying_source(member, None) == PayingSource("own_tokens")
    assert paying_source(outsider, "project-1") == PayingSource("own_tokens")

    unbind(team, payer, "project-1")
    assert paying_source(member, "project-1") == PayingSource("own_tokens")


def test_privileged_and_operator_members_never_draw_from_the_pool(central):
    payer, privileged = person("payer"), person("privileged")
    operator = person("operator", is_superuser=True)
    team = paid_team(central, payer)
    join(team, privileged)
    join(team, operator)
    set_group(privileged, "privileged")
    bind(team, payer, "project-1")
    for user in (privileged, operator):
        assert paying_source(user, "project-1") == PayingSource("own_account")


def _features(user):
    return set(resolve_effective_billing(app=APP, user=user).features)


def test_payer_and_accepted_members_hold_the_features_while_the_purchase_runs(central, monkeypatch):
    payer, member, invitee = person("payer"), person("member"), person("invitee")
    team = paid_team(central, payer)
    join(team, member)
    invite(team, payer, invitee.email)

    assert (_features(payer), _features(member), _features(invitee)) == ({"voice"}, {"voice"}, set())
    assert (access_state(member).status, access_state(member).source) == ("active", "team")
    assert access_state(payer).source == "team"
    assert access_state(invitee).status == "read_only"

    leave(member)
    assert _features(member) == set()
    assert access_state(member).status == "read_only"
    join(team, member)
    remove_member(team, payer, member.pk)
    assert _features(member) == set()

    travel(monkeypatch, timedelta(days=32))
    assert _features(payer) == set()
    assert access_state(payer).status == "read_only"
