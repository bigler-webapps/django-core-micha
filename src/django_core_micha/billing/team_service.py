"""Rules of purchased teams: payer, members, invitations, given seats, the projects the pool pays in and which
tokens pay.

A person is in at most one live team, as its payer or as a member. Every operation that changes a membership or
depends on one locks the person's user row first and the team row second.
"""
import logging
import unicodedata
from dataclasses import dataclass

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from django_core_micha.ai_policy.paid_declaration import ai_paid

from . import seat_invitations
from .config import counts_by_owner, project_owners, project_people
from .effective import billing_group
from .models import BillingTeam, BillingTeamInvitation, BillingTeamMember, BillingTeamProject, CentralPurchase
from .purchase_catalogue import entry
from .services import access_end, record_team_access_end, subscription_access, token_balance

log = logging.getLogger(__name__)

TEAM_POOL = "team_pool"
OWN_TOKENS = "own_tokens"
OWN_ACCOUNT = "own_account"  # pays no tokens anywhere: a free group, or anybody in a free app
PENDING = BillingTeamInvitation.PENDING
_MAX_EMAIL = BillingTeamInvitation._meta.get_field("email").max_length
_MAX_PROJECT_REF = BillingTeamProject._meta.get_field("project_ref").max_length
_MAX_NAME = BillingTeam._meta.get_field("own_name").max_length
# Unicode categories: control, format (bidirectional overrides, zero-width characters), line and paragraph
# separators, and lone surrogates, which cannot be stored at all.
_UNUSABLE_IN_NAME = ("Cc", "Cf", "Zl", "Zp", "Cs")
# Characters outside these categories that show nothing, so a name of them would look empty.
_BLANK_IN_NAME = frozenset("\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0")


class TeamError(Exception):
    def __init__(self, code, status=400):
        self.code = code
        self.status = status
        super().__init__(code)


@dataclass(frozen=True)
class PayingSource:
    source: str
    team: BillingTeam | None = None  # set exactly when the source is the team pool


@dataclass(frozen=True)
class OpenInvitation:
    invitation: BillingTeamInvitation
    can_accept: bool


def team_of(user):
    """The live team the user is the payer or a member of, else None."""
    if user is None or user.pk is None:
        return None
    live = BillingTeam.objects.filter(dissolved_at__isnull=True).select_related("purchase", "payer")
    return live.filter(payer_id=user.pk).first() or live.filter(members__user_id=user.pk).first()


def is_in_team(user):
    return team_of(user) is not None


@transaction.atomic
def refuses_team_checkout(user):
    """Whether a person may not buy a team; waits for a membership change that is in progress."""
    _lock_user(user.pk)
    return is_in_team(user)


def entitling_team_purchase(user, app, now):
    """The purchase behind the user's team while it gives payer and members their access."""
    team = team_of(user)
    purchase = team.purchase if team else None
    if not purchase or purchase.app != app:
        return None
    until = access_end(purchase.status, purchase.period_end)
    return purchase if until and until > now else None


def _pool_projects(team, project_refs):
    """Which references the pool pays in: with ``DCM_BILLING_PROJECTS`` the payer's own projects, else the bound."""
    if not project_refs:
        return set()
    if counts_by_owner():
        return {ref for ref, owner in project_owners(project_refs).items() if owner == team.payer_id}
    return set(team.projects.filter(project_ref__in=project_refs).values_list("project_ref", flat=True))


def _paying_sources(user, project_refs):
    """The paying source of each reference, in their order; the app is asked at most once."""
    if not ai_paid() or billing_group(user) in ("privileged", "operator"):
        return [PayingSource(OWN_ACCOUNT)] * len(project_refs)
    team = team_of(user)
    pooled = _pool_projects(team, [ref for ref in project_refs if isinstance(ref, str)]) if team else set()
    return [PayingSource(TEAM_POOL, team) if isinstance(ref, str) and ref in pooled else PayingSource(OWN_TOKENS)
            for ref in project_refs]


def paying_source(user, project_ref):
    """Which tokens pay a call of ``user`` in a project; falling back from a short pool is the caller's part.

    Raises ``config.ProjectsUnavailable`` when the app has to name the project's owner and cannot.
    """
    return _paying_sources(user, [project_ref])[0]


def source_balance(user, project_ref):
    """``{"source", "balance"}``: who pays for ``user`` in a project and what that source holds.

    The answer of ``GET team/sources/``, for apps. ``source`` is ``team_pool``, ``own_tokens`` or ``own_account``
    (balance ``None``). A pool without balance answers ``own_tokens``, as the guard then falls back to them.
    Raises ``config.ProjectsUnavailable`` like ``paying_source``.
    """
    return source_balances(user, [project_ref])[project_ref]


def source_balances(user, project_refs):
    """``{project_ref: source_balance}`` with one question to the app and one balance read per paying source."""
    answers, result = {}, {}
    for ref, paying in zip(project_refs, _paying_sources(user, project_refs)):
        if paying.source not in answers:
            answers[paying.source] = _with_balance(user, paying)
        result[ref] = answers[paying.source]
    return result


def _with_balance(user, paying):
    if paying.source == OWN_ACCOUNT:
        return {"source": OWN_ACCOUNT, "balance": None}
    if paying.team:
        pool = token_balance(paying.team)
        if pool > 0:
            return {"source": TEAM_POOL, "balance": pool}
    return {"source": OWN_TOKENS, "balance": token_balance(user)}


def team_name(team):
    """The payer's own name of the team, else the product name."""
    if team.own_name:
        return team.own_name
    row = entry(team.purchase.product_id)
    name = row.get("name") if row else None
    return name if isinstance(name, str) and name.strip() else team.purchase.product_id


def max_members(team):
    """The catalogue's cap including the payer; None when the current catalogue does not state one."""
    row = entry(team.purchase.product_id)
    return row["max_members"] if row and row["kind"] == "team_monthly" else None


def _occupied(team):
    """The places taken: the payer, the members and the pending invitations."""
    return 1 + team.members.count() + team.invitations.filter(status=PENDING).count()


def _lock_user(user_id):
    return get_user_model().objects.select_for_update().filter(pk=user_id).first()


def _lock_team(team_id):
    return BillingTeam.objects.select_for_update().filter(pk=team_id, dissolved_at__isnull=True).first()


def _payer_team(team, actor):
    """The locked live team, only for its payer."""
    locked = _lock_team(team.pk) if team is not None else None
    if locked is None or locked.payer_id != actor.pk:
        raise TeamError("not_team_payer", 403)
    return locked


def _address(value):
    if isinstance(value, str):
        address = value.strip().lower()
        try:
            validate_email(address)
        except ValidationError:
            pass
        else:
            if len(address) <= _MAX_EMAIL:
                return address
    raise TeamError("invalid_email", 400)


def _verified_emails(user):
    emails = EmailAddress.objects.filter(user_id=user.pk, verified=True).values_list("email", flat=True)
    return [email.lower() for email in emails]


def _notify_account(team, address):
    """The existing invitation mail, only when an account has verified the address."""
    known = EmailAddress.objects.filter(email__iexact=address, verified=True, user__is_active=True).first()
    if known:
        seat_invitations.mail_invitation(team, known.user_id, address)


def _verified_in_team(team, address):
    """Whether the payer or a member of the team has verified the address."""
    people = [team.payer_id, *team.members.values_list("user_id", flat=True)]
    return EmailAddress.objects.filter(user_id__in=people, verified=True, email__iexact=address).exists()


def invited_addresses(team, user_ids):
    """Per member the address they were invited under: the latest accepted one of this team that they verify."""
    accepted = list(team.invitations.filter(status=BillingTeamInvitation.ACCEPTED)
                    .order_by("-created_at", "-pk").values_list("email", flat=True))
    verified = {}
    rows = EmailAddress.objects.filter(user_id__in=user_ids, verified=True).values_list("user_id", "email")
    for user_id, email in rows:
        verified.setdefault(user_id, set()).add(email.lower())
    return {user_id: next((email for email in accepted if email in verified.get(user_id, ())), None)
            for user_id in user_ids}


def _own_name(value):
    """The trimmed own name, or None to return to the product name."""
    if value is None:
        return None
    if isinstance(value, str):
        name = value.strip()
        if not name:
            return None
        if len(name) <= _MAX_NAME and not any(
                char in _BLANK_IN_NAME or unicodedata.category(char) in _UNUSABLE_IN_NAME for char in name):
            return name
    raise TeamError("invalid_name", 400)


@transaction.atomic
def rename(team, payer, name):
    """Set or clear the team's own name and return the team."""
    locked = _payer_team(team, payer)
    locked.own_name = _own_name(name)
    locked.save(update_fields=("own_name",))
    return locked


@transaction.atomic
def invite(team, payer, email, *, app_sends_message=False):
    """Invite an address; the answer is the same whoever, if anyone, holds it.

    ``app_sends_message``: the calling app tells the person itself, so the core sends no mail. The HTTP API never
    sets it.
    """
    team = _payer_team(team, payer)
    address = _address(email)
    # One of the team's own people already has a place: no row and no mail, the same answer.
    if not team.invitations.filter(email=address, status=PENDING).exists() and not _verified_in_team(team, address):
        cap = max_members(team)
        if cap is None or _occupied(team) >= cap:
            raise TeamError("team_full", 409)
        team.invitations.create(email=address)
        if not app_sends_message:
            _notify_account(team, address)
    return dict(seat_invitations.INVITED)


@transaction.atomic
def withdraw(team, payer, invitation_id):
    team = _payer_team(team, payer)
    invitation = team.invitations.filter(pk=invitation_id).first()
    if invitation is None:  # another team's invitation reads like one that does not exist
        raise TeamError("not_team_payer", 403)
    if invitation.status != PENDING:
        raise TeamError("invitation_gone", 410)
    _close(invitation, BillingTeamInvitation.WITHDRAWN)


@transaction.atomic
def withdraw_by_address(payer, email):
    """End the pending invitation of the payer's live team to an address; whether there was one.

    For apps, which know the address and no invitation id.
    """
    try:
        address = _address(email)
    except TeamError:
        return False  # no invitation can have been made for it
    team = BillingTeam.objects.select_for_update().filter(payer_id=payer.pk, dissolved_at__isnull=True).first()
    if team is None:
        return False
    return bool(team.invitations.filter(email=address, status=PENDING).update(
        status=BillingTeamInvitation.WITHDRAWN))


@transaction.atomic
def give_seat(team, payer, user_id):
    """Give a member of the payer's own projects a seat that is valid at once, without their consent.

    Only with ``DCM_BILLING_PROJECTS``. Whoever could lose a seat or a subscription by it gets none, and every
    such reason reads alike. A repeated request takes no second place and sends no second mail.
    """
    if not counts_by_owner():
        raise TeamError("projects_not_by_owner", 404)
    if team is None or team.payer_id != payer.pk:  # refused before another person's row is locked
        raise TeamError("not_team_payer", 403)
    if type(user_id) is not int:
        raise TeamError("invalid_user", 400)
    user = _lock_user(user_id)
    team = _payer_team(team, payer)
    person = next((row for row in project_people(payer) if row.user_id == user_id), None)
    if person is None:
        raise TeamError("not_project_member", 404)
    if team.members.filter(user_id=user_id).exists():
        return
    # Without an active account and an address the person could not be told of the seat.
    if user is None or not user.is_active or not user.email or _in_or_becoming_team(user):
        raise TeamError("cannot_take_seat", 409)
    # An open invitation of this person must not hold a second place; a refusal below rolls this back.
    addresses = set(_verified_emails(user))
    if person.email:
        addresses.add(person.email.lower())
    team.invitations.filter(status=PENDING, email__in=addresses).update(status=BillingTeamInvitation.ENDED)
    cap = max_members(team)
    if cap is None or _occupied(team) >= cap:
        raise TeamError("team_full", 409)
    BillingTeamMember.objects.create(team=team, user_id=user.pk)
    seat_invitations.mail_given_seat(team.payer_id, user.pk, user.email)


def people_of_payer(team, payer):
    """The persons of the payer's own projects, each with whether they have a seat or an open seat invitation.

    ``invited`` compares only the address the app names, never an address of the account.
    """
    if not counts_by_owner():
        raise TeamError("projects_not_by_owner", 404)
    if team is None or team.payer_id != payer.pk:
        raise TeamError("not_team_payer", 403)
    seated = set(team.members.values_list("user_id", flat=True))
    invited = set(team.invitations.filter(status=PENDING).values_list("email", flat=True))
    return [{"user_id": person.user_id, "email": person.email, "name": person.name,
             "seat": person.user_id in seated,
             "invited": person.email is not None and person.email.lower() in invited}
            for person in project_people(payer)]


@transaction.atomic
def remove_member(team, payer, user_id):
    if team is None or team.payer_id != payer.pk:  # refused before another person's row is locked
        raise TeamError("not_team_payer", 403)
    _lock_user(user_id)
    team = _payer_team(team, payer)
    membership = team.members.filter(user_id=user_id).first()
    if membership is None:
        raise TeamError("unknown_member", 404)
    _record_access_end(team, [user_id])
    membership.delete()


@transaction.atomic
def leave(user):
    _lock_user(user.pk)
    membership = BillingTeamMember.objects.filter(user_id=user.pk).first()
    if membership is None:
        raise TeamError("not_team_member", 403)
    team = _lock_team(membership.team_id)
    if team:
        _record_access_end(team, [user.pk])
    BillingTeamMember.objects.filter(pk=membership.pk).delete()


def _record_access_end(team, user_ids):
    """Keep when these people's access through the team ended: now while it ran, else when it stopped."""
    now = timezone.now()
    runs_until, stopped_at = subscription_access(team.purchase, now)
    ended_at = now if runs_until else stopped_at
    if ended_at is None:
        return
    for user_id in user_ids:
        record_team_access_end(user_id, team.purchase.app, ended_at)


def _close(invitation, status):
    invitation.status = status
    invitation.save(update_fields=("status",))


def _own_pending_invitation(user, invitation_id):
    """The locked pending invitation addressed to the user, with its locked team."""
    found = BillingTeamInvitation.objects.filter(pk=invitation_id, email__in=_verified_emails(user)).first()
    if found is None:
        raise TeamError("not_invited", 403)
    team = BillingTeam.objects.select_for_update().get(pk=found.team_id)
    invitation = BillingTeamInvitation.objects.select_for_update().get(pk=found.pk)
    if invitation.status != PENDING or team.dissolved_at:
        raise TeamError("invitation_gone", 410)
    invitation.team = team
    return invitation


def _in_or_becoming_team(user):
    """In a team, or about to be its payer through an own team purchase that is not over."""
    return is_in_team(user) or CentralPurchase.objects.filter(user_id=user.pk,
        app=getattr(settings, "DCM_BILLING_APP", ""), kind="team_monthly",
        status__in=CentralPurchase.UNFINISHED).exists()


def _fits(team):
    """Whether a pending invitation, already counted as a place, can still become a membership."""
    cap = max_members(team)
    return cap is not None and _occupied(team) <= cap


@transaction.atomic
def accept(user, invitation_id):
    """Make the invited person a member and return the team."""
    _lock_user(user.pk)
    invitation = _own_pending_invitation(user, invitation_id)
    if _in_or_becoming_team(user):
        raise TeamError("already_in_team", 409)
    if not _fits(invitation.team):
        raise TeamError("team_full", 409)
    BillingTeamMember.objects.create(team=invitation.team, user_id=user.pk)
    _close(invitation, BillingTeamInvitation.ACCEPTED)
    # The person has their place: invitations to their other verified addresses must not hold further ones.
    invitation.team.invitations.filter(status=PENDING, email__in=_verified_emails(user)).update(
        status=BillingTeamInvitation.ENDED)
    return invitation.team


@transaction.atomic
def decline(user, invitation_id):
    _close(_own_pending_invitation(user, invitation_id), BillingTeamInvitation.DECLINED)


def open_invitations_for(user):
    """Pending invitations to any of the user's verified addresses, oldest first."""
    rows = BillingTeamInvitation.objects.filter(status=PENDING, email__in=_verified_emails(user),
        team__dissolved_at__isnull=True).select_related("team__payer", "team__purchase").order_by("created_at", "pk")
    blocked = _in_or_becoming_team(user)
    return [OpenInvitation(row, not blocked and _fits(row.team)) for row in rows]


def checked_project_ref(value):
    """The project reference if it can be stored and asked in a comma separated list, else ``invalid_project``."""
    if (isinstance(value, str) and value and value == value.strip() and len(value) <= _MAX_PROJECT_REF
            and "\x00" not in value and "," not in value):
        return value
    raise TeamError("invalid_project", 400)


def _refuse_binding_by_owner():
    """With ``DCM_BILLING_PROJECTS`` the owner decides; stored bindings stay as they are and have no effect."""
    if counts_by_owner():
        raise TeamError("projects_follow_owner", 409)


@transaction.atomic
def bind(team, payer, project_ref):
    _refuse_binding_by_owner()
    team = _payer_team(team, payer)
    team.projects.get_or_create(project_ref=checked_project_ref(project_ref))


@transaction.atomic
def unbind(team, payer, project_ref):
    _refuse_binding_by_owner()
    team = _payer_team(team, payer)
    team.projects.filter(project_ref=checked_project_ref(project_ref)).delete()


@transaction.atomic
def create_team_for_purchase(purchase):
    """The live team of a paid team purchase, created when missing; None when this purchase can have none."""
    _lock_user(purchase.user_id)
    team = BillingTeam.objects.select_for_update().filter(purchase=purchase).first()
    if team:
        return None if team.dissolved_at else team  # a dissolved team is never revived
    if BillingTeam.objects.filter(payer_id=purchase.user_id, dissolved_at__isnull=True).exists():
        log.warning("A second team purchase waits until the payer's current team has ended")
        return None
    membership = BillingTeamMember.objects.filter(user_id=purchase.user_id).first()
    if membership:  # the payer wins over an earlier membership
        _lock_team(membership.team_id)
        BillingTeamMember.objects.filter(pk=membership.pk).delete()
    return BillingTeam.objects.create(payer_id=purchase.user_id, purchase=purchase)


@transaction.atomic
def dissolve(team):
    """End the team, its memberships, pending invitations and bindings; the ledger stays."""
    team = _lock_team(team.pk)
    if team is None:
        return
    team.dissolved_at = timezone.now()
    team.save(update_fields=("dissolved_at",))
    _record_access_end(team, [team.payer_id, *team.members.values_list("user_id", flat=True)])
    team.members.all().delete()
    team.projects.all().delete()
    team.invitations.filter(status=PENDING).update(status=BillingTeamInvitation.ENDED)
