"""Shared support of the team tests: verified people, paid teams and refused team operations."""
import pytest
from allauth.account.models import EmailAddress

from django_core_micha.billing.models import BillingTeam
from django_core_micha.billing.purchase_sync import sync_purchases
from django_core_micha.billing.team_service import TeamError, accept, invite
from django_core_micha.billing.tests.purchase_support import TEAM, make_user, purchase


def verify(user, email=None, *, verified=True):
    EmailAddress.objects.create(user=user, email=email or user.email, verified=verified)
    return user


def person(name, **fields):
    """A user whose e-mail address is verified."""
    return verify(make_user(name, **fields))


def team_purchase(payer, purchase_id="team-1", **fields):
    return purchase(payer, purchase_id, kind="team_monthly", product_id=TEAM["id"], tokens=TEAM["tokens"], **fields)


def paid_team(central, payer, purchase_id="team-1"):
    central.purchases.append(team_purchase(payer, purchase_id))
    sync_purchases()
    return BillingTeam.objects.get(payer=payer, dissolved_at__isnull=True)


def invitation_to(team, user):
    return team.invitations.get(email=user.email, status="pending")


def join(team, user):
    invite(team, team.payer, user.email)
    accept(user, invitation_to(team, user).pk)


def refusal(operation, *args):
    with pytest.raises(TeamError) as caught:
        operation(*args)
    return caught.value.code, caught.value.status


class Projects:
    """An app's object of ``DCM_BILLING_PROJECTS``: owners and persons held in memory, every owner question kept."""

    def __init__(self):
        self.owned = {}  # project reference -> owner's user id
        self.listed = {}  # payer's user id -> persons of the payer's projects
        self.asked = []  # the references of every ``owners`` question
        self.failure = None  # raised by both answers while set

    def owners(self, project_refs):
        self.asked.append(list(project_refs))
        if self.failure:
            raise self.failure
        return {ref: self.owned[ref] for ref in project_refs if ref in self.owned}

    def people(self, payer):
        if self.failure:
            raise self.failure
        return [dict(row) for row in self.listed.get(payer.pk, [])]

    def add_member(self, payer, user, *, email=None, name="Project member"):
        self.listed.setdefault(payer.pk, []).append({"user_id": user.pk, "email": email, "name": name})

    def add_invitation(self, payer, email, name="Invited person"):
        self.listed.setdefault(payer.pk, []).append({"user_id": None, "email": email, "name": name})


PROJECTS = Projects()  # the object a dotted-path setting names
