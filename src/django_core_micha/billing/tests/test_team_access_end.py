"""Former team members keep the end of their access, and accepting closes a person's other invitations."""
from datetime import timedelta

import pytest

from django_core_micha.billing.models import TeamAccessEnd, TokenEntry
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import access_state, record_team_access_end
from django_core_micha.billing.team_service import accept, invite, leave, remove_member
from django_core_micha.billing.tests.purchase_support import APP, TEAM_CATALOGUE, setup_central, travel
from django_core_micha.billing.tests.team_support import join, paid_team, person, verify

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


def _state(user):
    state = access_state(user)
    return state.status, state.ends_at


def test_leaving_and_removal_end_the_access_at_that_moment(central, monkeypatch):
    leaver, removed = person("leaver"), person("removed")
    team = paid_team(central, person("payer"))
    join(team, leaver)
    join(team, removed)

    moment = travel(monkeypatch, timedelta(days=1))
    leave(leaver)
    remove_member(team, team.payer, removed.pk)
    assert _state(leaver) == _state(removed) == ("read_only", moment)


def test_a_dissolved_team_ends_the_access_of_payer_and_members(central, monkeypatch):
    payer, member = person("payer"), person("member")
    join(paid_team(central, payer), member)

    moment = travel(monkeypatch, timedelta(days=1))
    stopped = moment - timedelta(hours=1)  # the purchase had ended before this sync learned of it
    central.purchases = [dict(central.purchases[0], status="ended", updated_at=stopped.isoformat())]
    sync_purchases()
    assert _state(payer) == _state(member) == ("read_only", stopped)


def test_leaving_after_the_period_ended_names_the_period_end(central, monkeypatch):
    member = person("member")
    team = paid_team(central, person("payer"))
    join(team, member)

    travel(monkeypatch, timedelta(days=40))
    leave(member)
    assert _state(member) == ("read_only", team.purchase.period_end)


def test_one_end_is_kept_per_person_and_only_a_later_one_replaces_it(central, monkeypatch):
    member = person("member")
    team = paid_team(central, person("payer"))
    join(team, member)
    ledger = TokenEntry.objects.count()
    first = travel(monkeypatch, timedelta(days=1))
    leave(member)
    join(team, member)
    second = travel(monkeypatch, timedelta(days=1))
    leave(member)
    record_team_access_end(member.pk, APP, first)  # an earlier end arriving late

    assert list(TeamAccessEnd.objects.values_list("user_id", "ended_at")) == [(member.pk, second)]
    assert TokenEntry.objects.count() == ledger  # the end is not a ledger fact
    member.delete()
    assert not TeamAccessEnd.objects.exists()


def test_accepting_closes_the_other_invitations_of_the_same_person(central):
    member = verify(person("member"), "second@example.test")
    team = paid_team(central, person("payer"))
    invite(team, team.payer, member.email)
    invite(team, team.payer, "second@example.test")
    accept(member, team.invitations.get(email=member.email).pk)

    assert not team.invitations.filter(status="pending").exists()
    invite(team, team.payer, "free@example.test")  # the third place is free again
    assert team.invitations.filter(status="pending").count() == 1
