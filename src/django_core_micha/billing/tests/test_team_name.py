"""The payer's own name of a team: who sees it, what is accepted and that it does not outlive the team."""
import json

import pytest
from django.test import Client

from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.team_service import invite
from django_core_micha.billing.tests.purchase_support import (
    PREFIX, TEAM_CATALOGUE, setup_central, use_billing_urls,
)
from django_core_micha.billing.tests.team_support import join, paid_team, person, team_purchase

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    use_billing_urls(settings)
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


@pytest.fixture
def team(central):
    return paid_team(central, person("payer"))


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _rename(user, body):
    data = body if isinstance(body, bytes) else json.dumps(body)
    response = _client(user).post(PREFIX + "team/name/", data=data, content_type="application/json")
    return response.status_code, response.json()


def _overview(user):
    return _client(user).get(PREFIX + "team/").json()


def test_the_own_name_replaces_the_product_name_for_everybody(team):
    member, invitee = person("member"), person("invitee")
    join(team, member)
    invite(team, team.payer, invitee.email)

    assert _rename(team.payer, {"name": "  Crew  "}) == (200, {"name": "Crew", "own_name": "Crew"})
    payer_view = _overview(team.payer)["team"]
    member_view = _overview(member)["team"]
    assert (payer_view["name"], payer_view["own_name"]) == ("Crew", "Crew")
    assert member_view["name"] == "Crew" and "own_name" not in member_view
    assert _overview(invitee)["invitations"][0]["team_name"] == "Crew"

    for cleared in (None, "", "   "):
        _rename(team.payer, {"name": "Crew"})
        assert _rename(team.payer, {"name": cleared}) == (200, {"name": "Team plan", "own_name": None})


def test_an_unusable_name_is_refused_and_keeps_the_current_one(team):
    assert _rename(team.payer, {"name": "n" * 80})[0] == 200
    for body in ({"name": "n" * 81}, {"name": "a\nb"}, {"name": "a\x00b"}, {"name": "a\ud800"}, {"name": 5},
                 {"name": False}, {}, [], b"{broken"):
        assert _rename(team.payer, body) == (400, {"detail": "invalid_name"}), body
    assert _overview(team.payer)["team"]["own_name"] == "n" * 80


@pytest.mark.parametrize("hidden", [
    "\u202e", "\u202d", "\u2066",  # bidirectional override and isolate
    "\u200b", "\u200d", "\u200f", "\ufeff",  # zero width
    "\u2028", "\u2029",  # line and paragraph separator
    "\u034f", "\u115f", "\u1160", "\u17b4", "\u17b5", "\u2800", "\u3164", "\uffa0",  # blank
])
def test_a_name_with_invisible_or_reordering_characters_is_refused(team, hidden):
    assert _rename(team.payer, {"name": f"Cr{hidden}ew"}) == (400, {"detail": "invalid_name"})
    assert _overview(team.payer)["team"]["own_name"] is None


def test_a_new_team_after_a_dissolved_one_starts_without_an_own_name(central, team):
    _rename(team.payer, {"name": "Crew"})
    central.purchases = [dict(central.purchases[0], status="ended")]
    sync_purchases()
    central.purchases.append(team_purchase(team.payer, "team-2"))
    sync_purchases()

    view = _overview(team.payer)["team"]
    assert (view["name"], view["own_name"]) == ("Team plan", None)


def test_the_name_is_set_with_post_only(team):
    assert _client(team.payer).get(PREFIX + "team/name/").status_code == 405
