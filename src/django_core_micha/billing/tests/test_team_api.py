"""The team API: what each role sees and may do, and answers that tell nothing about other accounts."""
import json
from urllib.parse import quote

import pytest
from django.test import Client

from django_core_micha.ai_policy.groups import set_group
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.services import debit_tokens, grant_tokens
from django_core_micha.billing.team_service import accept, bind, invite, source_balance, team_of
from django_core_micha.billing.tests.purchase_support import (
    CATALOGUE, PREFIX, TEAM, TEAM_CATALOGUE, make_user, setup_central, use_billing_urls,
)
from django_core_micha.billing.tests.team_support import invitation_to, join, paid_team, person, verify
from django_core_micha.ai_policy.tests.ai_config_support import store_config

pytestmark = pytest.mark.django_db


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    use_billing_urls(settings)
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


@pytest.fixture
def team(central):
    return paid_team(central, person("payer", first_name="Pia", last_name="Payer"))


def client_of(user=None, **options):
    client = Client(**options)
    if user is not None:
        client.force_login(user)
    return client


def call(user, method, path, body=None):
    send = getattr(client_of(user), method)
    if body is None:
        return send(PREFIX + path)
    data = body if isinstance(body, bytes) else json.dumps(body)
    return send(PREFIX + path, data=data, content_type="application/json")


def answer(user, method, path, body=None):
    response = call(user, method, path, body)
    return response.status_code, response.json()


def refused(code, status):
    return status, {"detail": code}


def overview(user):
    response = call(user, "get", "team/")
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    return response.json()


def test_the_overview_shows_each_role_only_its_own_part(team):
    member, invitee, outsider = person("member"), person("invitee"), person("outsider")
    join(team, member)
    invite(team, team.payer, invitee.email)
    bind(team, team.payer, "project-1")
    pending = invitation_to(team, invitee)
    shared = {"name": "Team plan", "payer_name": "Pia Payer", "pool_balance": 1000, "projects": ["project-1"],
              "period_end": team.purchase.period_end.isoformat()}

    assert overview(team.payer) == {"invitations": [], "team": {
        **shared, "role": "payer", "max_members": 3, "own_name": None,
        "members": [{"user_id": member.pk, "name": "", "email": member.email}],
        "invitations": [{"id": pending.pk, "email": invitee.email, "created_at": pending.created_at.isoformat()}]}}
    assert overview(member) == {"invitations": [], "team": {**shared, "role": "member"}}
    assert overview(invitee) == {"team": None, "invitations": [
        {"id": pending.pk, "team_name": "Team plan", "payer_name": "Pia Payer", "can_accept": True,
         "period_end": team.purchase.period_end.isoformat()}]}
    assert overview(outsider) == {"team": None, "invitations": []}


def test_every_route_needs_a_session(team):
    for method, path in (("get", "team/"), ("post", "team/invitations/"), ("delete", "team/invitations/1/"),
                         ("post", "team/invitations/1/accept/"), ("post", "team/invitations/1/decline/"),
                         ("delete", "team/members/1/"), ("put", "team/bindings/p/"), ("delete", "team/bindings/p/"),
                         ("post", "team/leave/"), ("get", "team/sources/?projects=p"), ("post", "team/name/")):
        assert answer(None, method, path) == refused("authentication_required", 401), path


def test_every_mutation_enforces_csrf(team):
    store_config(catalogue=[*CATALOGUE, dict(TEAM, max_members=20)])
    member, removed = person("member"), person("removed")
    join(team, member)
    join(team, removed)
    accepting, declining, withdrawn = person("accepting"), person("declining"), person("withdrawn")
    for invitee in (accepting, declining, withdrawn):
        invite(team, team.payer, invitee.email)
    bind(team, team.payer, "project-1")
    accept_id, decline_id, withdraw_id = (
        invitation_to(team, invitee).pk for invitee in (accepting, declining, withdrawn))
    routes = (
        (team.payer, "post", "team/invitations/", {"email": "new@example.test"}),
        (team.payer, "delete", f"team/invitations/{withdraw_id}/", None),
        (accepting, "post", f"team/invitations/{accept_id}/accept/", None),
        (declining, "post", f"team/invitations/{decline_id}/decline/", None),
        (team.payer, "delete", f"team/members/{removed.pk}/", None),
        (team.payer, "put", "team/bindings/project-2/", None),
        (team.payer, "delete", "team/bindings/project-1/", None),
        (team.payer, "post", "team/name/", {"name": "Crew"}),
        (member, "post", "team/leave/", None),
    )

    def send(actor, method, path, body, enforce):
        options = {} if body is None else {"data": json.dumps(body), "content_type": "application/json"}
        return getattr(client_of(actor, enforce_csrf_checks=enforce), method)(PREFIX + path, **options)

    for actor, method, path, body in routes:
        response = send(actor, method, path, body, True)
        # Django's own failure page; every answer of the service is JSON.
        assert response.status_code == 403 and response["Content-Type"].startswith("text/html"), path
    assert list(team.projects.values_list("project_ref", flat=True)) == ["project-1"]
    assert team.invitations.filter(status="pending").count() == 3 and team.members.count() == 2

    for actor, method, path, body in routes:
        response = send(actor, method, path, body, False)
        assert response.status_code in (200, 202) and response["Content-Type"] == "application/json", path


def test_payer_routes_refuse_every_other_role_alike_for_known_and_unknown_ids(central, team):
    member, invitee, outsider = person("member"), person("invitee"), person("outsider")
    other = paid_team(central, person("other"), "team-2")
    join(team, member)
    invite(team, team.payer, invitee.email)
    bind(team, team.payer, "project-1")
    pending = invitation_to(team, invitee)
    denied = refused("not_team_payer", 403)

    for actor in (member, invitee, outsider):
        for method, path, body in (
                ("post", "team/invitations/", {"email": "new@example.test"}),
                ("post", "team/invitations/", b"{broken"),
                ("delete", f"team/invitations/{pending.pk}/", None),
                ("delete", f"team/invitations/{pending.pk + 1000}/", None),
                ("delete", f"team/members/{member.pk}/", None),
                ("delete", f"team/members/{member.pk + 1000}/", None),
                ("put", "team/bindings/project-2/", None),
                ("put", f"team/bindings/{quote(' blank')}/", None),
                ("delete", "team/bindings/project-1/", None),
                ("post", "team/name/", {"name": "Mine"}),
                ("post", "team/name/", b"{broken")):
            assert answer(actor, method, path, body) == denied, (actor.username, method, path)
    # Another team's payer reaches nothing of this team, and cannot tell it from an id that does not exist.
    for invitation_id in (pending.pk, pending.pk + 1000):
        assert answer(other.payer, "delete", f"team/invitations/{invitation_id}/") == denied
    for user_id in (member.pk, member.pk + 1000):
        assert answer(other.payer, "delete", f"team/members/{user_id}/") == refused("unknown_member", 404)

    pending.refresh_from_db()
    assert pending.status == "pending" and team_of(member) == team
    assert list(team.projects.values_list("project_ref", flat=True)) == ["project-1"]


def test_only_the_addressee_answers_an_invitation_and_only_members_leave(team):
    member, invitee, stranger = person("member"), person("invitee"), person("stranger")
    join(team, member)
    assert answer(team.payer, "post", "team/invitations/", {"email": invitee.email}) == (202, {"status": "invited"})
    pending = invitation_to(team, invitee)

    for actor in (stranger, member, team.payer):
        for invitation_id in (pending.pk, pending.pk + 1000):
            for action in ("accept", "decline"):
                assert answer(actor, "post", f"team/invitations/{invitation_id}/{action}/") == refused(
                    "not_invited", 403)
    for actor in (team.payer, invitee, stranger):
        assert answer(actor, "post", "team/leave/") == refused("not_team_member", 403)

    assert answer(invitee, "post", f"team/invitations/{pending.pk}/accept/") == (200, {"status": "accepted"})
    assert team_of(invitee) == team
    assert answer(invitee, "post", "team/leave/") == (200, {"status": "left"})
    assert team_of(invitee) is None


def test_accepting_leaves_invitations_to_unverified_and_other_peoples_addresses_open(team):
    store_config(catalogue=[*CATALOGUE, dict(TEAM, max_members=20)])
    member = verify(person("member"), "unproven@example.test", verified=False)
    other = person("other")
    invite(team, team.payer, "unproven@example.test")
    invite(team, team.payer, other.email)
    join(team, member)
    assert team_of(member) == team
    assert set(team.invitations.filter(status="pending").values_list("email", flat=True)) == {
        "unproven@example.test", other.email}


def test_a_person_in_a_team_keeps_the_pending_invitation(central, team):
    member = person("member")
    other = paid_team(central, person("other"), "team-2")
    join(team, member)
    invite(other, other.payer, member.email)
    pending = invitation_to(other, member)

    assert overview(member)["invitations"][0]["can_accept"] is False
    assert answer(member, "post", f"team/invitations/{pending.pk}/accept/") == refused("already_in_team", 409)
    assert answer(member, "post", f"team/invitations/{pending.pk}/decline/") == (200, {"status": "declined"})


def test_a_withdrawn_or_ended_invitation_is_gone_for_its_addressee(central, team):
    withdrawn_for, ended_for = person("withdrawn"), person("ended")
    invite(team, team.payer, withdrawn_for.email)
    invite(team, team.payer, ended_for.email)
    withdrawn = invitation_to(team, withdrawn_for)
    ended = invitation_to(team, ended_for)
    assert answer(team.payer, "delete", f"team/invitations/{withdrawn.pk}/") == (200, {"status": "withdrawn"})
    central.purchases = [dict(central.purchases[0], status="ended")]
    sync_purchases()

    for actor, invitation in ((withdrawn_for, withdrawn), (ended_for, ended)):
        for action in ("accept", "decline"):
            assert answer(actor, "post", f"team/invitations/{invitation.pk}/{action}/") == refused(
                "invitation_gone", 410)


def test_the_payer_cannot_withdraw_an_invitation_that_is_no_longer_pending(team):
    member, invitee = person("member"), person("invitee")
    join(team, member)
    invite(team, team.payer, invitee.email)
    accepted = team.invitations.get(email=member.email)
    pending = invitation_to(team, invitee)
    assert answer(team.payer, "delete", f"team/invitations/{pending.pk}/") == (200, {"status": "withdrawn"})
    for invitation in (accepted, pending):
        assert answer(team.payer, "delete", f"team/invitations/{invitation.pk}/") == refused("invitation_gone", 410)


def test_a_member_is_shown_under_the_invited_address_not_the_primary_one(team):
    member = verify(person("member"), "second@example.test")
    invite(team, team.payer, "second@example.test")
    accept(member, team.invitations.get(email="second@example.test").pk)
    assert overview(team.payer)["team"]["members"] == [
        {"user_id": member.pk, "name": "", "email": "second@example.test"}]


def test_the_invitation_answer_is_the_same_for_every_address(central, team):
    store_config(catalogue=[*CATALOGUE, dict(TEAM, max_members=20)])
    member, elsewhere = person("member"), person("elsewhere")
    join(team, member)
    join(paid_team(central, person("other"), "team-2"), elsewhere)
    unverified = verify(make_user("unverified"), verified=False)
    addresses = ["unknown@example.test", unverified.email, elsewhere.email, "unknown@example.test", member.email,
                 team.payer.email]

    answers = [call(team.payer, "post", "team/invitations/", {"email": address}) for address in addresses]
    assert len({(response.status_code, response.content) for response in answers}) == 1
    assert (answers[0].status_code, answers[0].json()) == (202, {"status": "invited"})
    for body in (b"{broken", [], {}, {"email": 5}, {"email": "no-at-sign"}):
        assert answer(team.payer, "post", "team/invitations/", body) == refused("invalid_email", 400)


def test_only_a_full_team_answers_an_invitation_differently(team):
    for name in ("one", "two"):
        assert call(team.payer, "post", "team/invitations/", {"email": f"{name}@example.test"}).status_code == 202
    assert answer(team.payer, "post", "team/invitations/", {"email": "three@example.test"}) == refused(
        "team_full", 409)


def test_the_payer_removes_a_member_in_one_call(team):
    member = person("member")
    join(team, member)
    assert answer(team.payer, "delete", f"team/members/{member.pk}/") == (200, {"status": "removed"})
    assert team_of(member) is None
    for user_id in (member.pk, team.payer.pk):
        assert answer(team.payer, "delete", f"team/members/{user_id}/") == refused("unknown_member", 404)


def test_the_payer_binds_and_unbinds_a_project_in_one_call(central, team):
    other = paid_team(central, person("other"), "team-2")
    bound, unbound = (200, {"project_ref": "org/p-1", "bound": True}), (200, {"project_ref": "org/p-1", "bound": False})
    assert answer(team.payer, "put", "team/bindings/org/p-1/") == bound
    assert answer(team.payer, "put", "team/bindings/org/p-1/") == bound
    assert answer(other.payer, "put", "team/bindings/org/p-1/") == bound  # says nothing about the first team
    assert list(team.projects.values_list("project_ref", flat=True)) == ["org/p-1"]

    assert answer(team.payer, "delete", "team/bindings/org/p-1/") == unbound
    assert answer(team.payer, "delete", "team/bindings/org/p-1/") == unbound
    assert not team.projects.exists() and other.projects.count() == 1

    for reference in ("", " ", " lead", "trail ", "a,b", "p" * 201):
        for method in ("put", "delete"):
            assert answer(team.payer, method, f"team/bindings/{quote(reference)}/") == refused(
                "invalid_project", 400), reference
    assert call(team.payer, "put", f"team/bindings/{'p' * 200}/").status_code == 200


def test_the_sources_list_is_checked_and_duplicates_collapse(team):
    own = {"source": "own_tokens", "balance": 0}
    bind(team, team.payer, "a")

    assert answer(team.payer, "get", "team/sources/?projects=a,b,a") == (
        200, {"sources": {"a": {"source": "team_pool", "balance": 1000}, "b": own}})
    assert answer(team.payer, "get", "team/sources/") == (200, {"sources": {}})
    assert call(team.payer, "get", "team/sources/?projects=" + ",".join(f"p{n}" for n in range(100))).status_code == 200
    assert answer(team.payer, "get", "team/sources/?projects=" + ",".join(["a"] * 101)) == refused(
        "too_many_projects", 400)
    for projects in ("a,,b", "a,", "%20a", "p" * 201, "a%00"):
        assert answer(team.payer, "get", f"team/sources/?projects={projects}") == refused("invalid_project", 400)
    assert call(team.payer, "get", "team/sources/?projects=a")["Cache-Control"] == "no-store"


def test_the_public_paying_source_answers_like_the_sources_route(team):
    member, outsider, privileged = person("member"), person("outsider"), person("privileged")
    join(team, member)
    join(team, privileged)
    set_group(privileged, "privileged")
    grant_tokens(outsider, 7, reference="own-outsider", purpose="test")
    bind(team, team.payer, "a")

    def check(user, project, source, balance):
        expected = {"source": source, "balance": balance}
        assert source_balance(user, project) == expected
        assert answer(user, "get", f"team/sources/?projects={project}") == (200, {"sources": {project: expected}})

    check(member, "a", "team_pool", 1000)
    check(member, "b", "own_tokens", 0)
    check(outsider, "a", "own_tokens", 7)
    check(privileged, "a", "own_account", None)
    debit_tokens(team, 1000, purpose="use", reference="drain")
    check(member, "a", "own_tokens", 0)
