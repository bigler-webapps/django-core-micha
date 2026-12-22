"""Invitations and membership: who may do what, the member cap and one team per person."""
import pytest
from django.core.cache import cache

from django_core_micha.billing import seat_invitations
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.team_service import (
    accept, bind, decline, invite, leave, open_invitations_for, remove_member, team_of, unbind, withdraw,
)
from django_core_micha.billing.tests.purchase_support import (
    CATALOGUE, TEAM, TEAM_CATALOGUE, make_user, setup_central,
)
from django_core_micha.billing.tests.team_support import (
    invitation_to, join, paid_team, person, refusal, team_purchase, verify,
)
from django_core_micha.ai_policy.tests.ai_config_support import store_config

pytestmark = pytest.mark.django_db

INVITED = {"status": "invited"}


@pytest.fixture
def central(monkeypatch, settings, tmp_path):
    return setup_central(monkeypatch, settings, tmp_path, catalogue=TEAM_CATALOGUE)


@pytest.fixture
def team(central):
    return paid_team(central, person("payer"))


def _set_cap(members):
    store_config(catalogue=[*CATALOGUE, dict(TEAM, max_members=members)])


def test_only_the_account_with_the_verified_address_accepts_or_declines(team):
    invitee, stranger = person("invitee"), person("stranger")
    assert invite(team, team.payer, "  Invitee@Example.TEST ") == INVITED
    invitation = invitation_to(team, invitee)

    for operation in (accept, decline):
        for actor in (stranger, team.payer):
            assert refusal(operation, actor, invitation.pk) == ("not_invited", 403)
        assert refusal(operation, stranger, invitation.pk + 1000) == ("not_invited", 403)

    assert accept(invitee, invitation.pk) == team
    assert team_of(invitee) == team


def test_an_unverified_address_sees_and_accepts_nothing(team):
    unverified = verify(make_user("unverified"), verified=False)
    invite(team, team.payer, unverified.email)
    assert open_invitations_for(unverified) == []
    assert refusal(accept, unverified, invitation_to(team, unverified).pk) == ("not_invited", 403)


def test_an_invitation_to_a_second_verified_address_is_offered(team):
    invitee = verify(person("invitee"), "second@example.test")
    invite(team, team.payer, "second@example.test")
    [offered] = open_invitations_for(invitee)
    assert offered.can_accept
    accept(invitee, offered.invitation.pk)
    assert team_of(invitee) == team


def test_a_closed_invitation_is_gone_for_its_addressee_only(team):
    invitee, stranger = person("invitee"), person("stranger")
    invite(team, team.payer, invitee.email)
    withdrawn = invitation_to(team, invitee)
    withdraw(team, team.payer, withdrawn.pk)
    invite(team, team.payer, invitee.email)
    declined = invitation_to(team, invitee)
    decline(invitee, declined.pk)

    for invitation in (withdrawn, declined):
        assert refusal(accept, invitee, invitation.pk) == ("invitation_gone", 410)
        assert refusal(decline, invitee, invitation.pk) == ("invitation_gone", 410)
        assert refusal(accept, stranger, invitation.pk) == ("not_invited", 403)
    assert team_of(invitee) is None


def test_only_the_payer_manages_invitations_members_and_bindings(central, team):
    member, invitee, outsider = person("member"), person("invitee"), person("outsider")
    other = paid_team(central, person("other"), "team-2")
    join(team, member)
    invite(team, team.payer, invitee.email)
    bind(team, team.payer, "project-1")
    pending = invitation_to(team, invitee)
    denied = ("not_team_payer", 403)

    for actor in (member, invitee, outsider, other.payer):
        assert refusal(invite, team, actor, "new@example.test") == denied
        assert refusal(withdraw, team, actor, pending.pk) == denied
        assert refusal(withdraw, team, actor, pending.pk + 1000) == denied
        assert refusal(remove_member, team, actor, member.pk) == denied
        assert refusal(bind, team, actor, "project-2") == denied
        assert refusal(unbind, team, actor, "project-1") == denied
    assert refusal(invite, None, outsider, "new@example.test") == denied
    # A payer cannot reach another team's invitation through the own team.
    assert refusal(withdraw, other, other.payer, pending.pk) == denied
    assert refusal(remove_member, other, other.payer, member.pk) == ("unknown_member", 404)

    pending.refresh_from_db()
    assert pending.status == "pending"
    assert team_of(member) == team
    assert list(team.projects.values_list("project_ref", flat=True)) == ["project-1"]

    withdraw(team, team.payer, pending.pk)
    remove_member(team, team.payer, member.pk)
    pending.refresh_from_db()
    assert pending.status == "withdrawn"
    assert team_of(member) is None


def test_members_and_pending_invitations_stay_within_the_cap(team):
    first, second, third = person("first"), person("second"), person("third")
    join(team, first)
    invite(team, team.payer, second.email)
    assert refusal(invite, team, team.payer, third.email) == ("team_full", 409)
    assert invite(team, team.payer, second.email) == INVITED  # a repeated address takes no further place
    withdraw(team, team.payer, invitation_to(team, second).pk)
    assert invite(team, team.payer, third.email) == INVITED


@pytest.mark.parametrize("catalogue", [[*CATALOGUE, dict(TEAM, max_members=2)], CATALOGUE],
                         ids=["lowered_cap", "entry_gone"])
def test_a_cap_that_no_longer_fits_stops_invitations_and_accepts(team, catalogue):
    first, second = person("first"), person("second")
    invite(team, team.payer, first.email)
    invite(team, team.payer, second.email)
    store_config(catalogue=list(catalogue))

    assert refusal(invite, team, team.payer, "third@example.test") == ("team_full", 409)
    [offered] = open_invitations_for(first)
    assert not offered.can_accept
    assert refusal(accept, first, offered.invitation.pk) == ("team_full", 409)
    assert invitation_to(team, first).pk == offered.invitation.pk


def test_a_member_leaves_and_neither_payer_nor_outsider_can(team):
    member, outsider = person("member"), person("outsider")
    join(team, member)
    leave(member)
    assert team_of(member) is None
    for actor in (member, outsider, team.payer):
        assert refusal(leave, actor) == ("not_team_member", 403)
    assert team_of(team.payer) == team


def test_a_person_in_a_team_cannot_accept_until_they_have_left(central, team):
    member = person("member")
    other = paid_team(central, person("other"), "team-2")
    join(team, member)
    invite(other, other.payer, member.email)
    invite(other, other.payer, team.payer.email)

    for user in (member, team.payer):
        [offered] = open_invitations_for(user)
        assert not offered.can_accept
        assert refusal(accept, user, offered.invitation.pk) == ("already_in_team", 409)
        assert invitation_to(other, user).pk == offered.invitation.pk

    leave(member)
    [offered] = open_invitations_for(member)
    assert offered.can_accept
    accept(member, offered.invitation.pk)
    assert team_of(member) == other


def test_an_own_unfinished_team_purchase_blocks_accepting(central, team):
    buyer = person("buyer")
    central.purchases.append(team_purchase(buyer, "pending-team", status="pending",
                                           period_start=None, period_end=None))
    sync_purchases()
    invite(team, team.payer, buyer.email)
    [offered] = open_invitations_for(buyer)
    assert not offered.can_accept
    assert refusal(accept, buyer, offered.invitation.pk) == ("already_in_team", 409)

    central.purchases[-1]["status"] = "ended"
    sync_purchases()
    accept(buyer, offered.invitation.pk)
    assert team_of(buyer) == team


def test_the_invite_answer_tells_nothing_about_the_address(central, team):
    _set_cap(20)
    member, free, elsewhere = person("member"), person("free"), person("elsewhere")
    join(team, member)
    other = paid_team(central, person("other"), "team-2")
    join(other, elsewhere)
    addresses = [free.email, elsewhere.email, other.payer.email, "unknown@example.test",
                 verify(make_user("unverified"), verified=False).email]

    assert [invite(team, team.payer, address) for address in [*addresses, member.email] * 2] == [INVITED] * 12
    assert sorted(team.invitations.filter(status="pending").values_list("email", flat=True)) == sorted(addresses)


def test_an_address_of_the_teams_own_people_takes_no_second_place(team):
    member = verify(person("member"), "Second@Example.test")
    join(team, member)
    before = team.invitations.count()
    for address in (team.payer.email.upper(), member.email, "second@example.test"):
        assert invite(team, team.payer, address) == INVITED
    assert team.invitations.count() == before
    assert invite(team, team.payer, "free@example.test") == INVITED  # the third place is still open


def test_only_a_pending_invitation_can_be_withdrawn(team):
    member = person("member")
    join(team, member)
    accepted = team.invitations.get(email=member.email)
    assert refusal(withdraw, team, team.payer, accepted.pk) == ("invitation_gone", 410)

    invite(team, team.payer, "free@example.test")
    pending = team.invitations.get(email="free@example.test")
    withdraw(team, team.payer, pending.pk)
    assert refusal(withdraw, team, team.payer, pending.pk) == ("invitation_gone", 410)
    accepted.refresh_from_db()
    assert accepted.status == "accepted" and team_of(member) == team


def test_only_an_address_with_a_verified_account_is_mailed(team, monkeypatch, mailoutbox,
                                                           django_capture_on_commit_callbacks):
    cache.clear()
    monkeypatch.setattr(seat_invitations, "_run_detached", lambda function: function())
    invitee = person("invitee")
    unverified = verify(make_user("unverified"), verified=False)
    with django_capture_on_commit_callbacks(execute=True):
        invite(team, team.payer, invitee.email)
        invite(team, team.payer, unverified.email)
    assert [message.to for message in mailoutbox] == [[invitee.email]]


def test_an_inactive_account_is_not_mailed_and_answers_the_same(team, monkeypatch, mailoutbox,
                                                               django_capture_on_commit_callbacks):
    cache.clear()
    monkeypatch.setattr(seat_invitations, "_run_detached", lambda function: function())
    inactive = verify(make_user("inactive", is_active=False))
    active = person("active")
    with django_capture_on_commit_callbacks(execute=True):
        answers = [invite(team, team.payer, user.email) for user in (inactive, active)]
    assert answers == [INVITED, INVITED]
    assert [message.to for message in mailoutbox] == [[active.email]]


def test_a_reference_with_outer_blanks_cannot_be_bound(team):
    assert refusal(bind, team, team.payer, " x ") == ("invalid_project", 400)
    assert not team.projects.exists()


def test_malformed_input_is_refused(team):
    for address in (None, "", "not-an-address", "a" * 250 + "@example.test"):
        assert refusal(invite, team, team.payer, address) == ("invalid_email", 400)
    for reference in (None, "", "   ", "p" * 201, 7):
        assert refusal(bind, team, team.payer, reference) == ("invalid_project", 400)
    assert not team.invitations.exists() and not team.projects.exists()
