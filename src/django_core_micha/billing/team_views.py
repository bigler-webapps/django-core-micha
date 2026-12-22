"""The app API of purchased teams; who may do what is decided in ``team_service``.

Every answer is uncacheable and a refusal is ``{"detail": <code>}``.
"""
import json
from functools import wraps

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import team_service
from .seat_invitations import payer_name
from .services import token_balance

_MAX_SOURCES = 100


def _answer(body, status=200):
    response = JsonResponse(body, status=status)
    response["Cache-Control"] = "no-store"
    return response


def _team_api(view):
    """For signed-in users only; the view returns the body, or the body and its status."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _answer({"detail": "authentication_required"}, 401)
        try:
            result = view(request, *args, **kwargs)
        except team_service.TeamError as exc:
            return _answer({"detail": exc.code}, exc.status)
        return _answer(*result) if isinstance(result, tuple) else _answer(result)

    return wrapped


def _period_end(team):
    end = team.purchase.period_end
    return end.isoformat() if end else None


def _team_body(user, team):
    """The user's own team; only the payer sees members, invitations and the member cap."""
    is_payer = team.payer_id == user.pk
    body = {"role": "payer" if is_payer else "member", "name": team_service.team_name(team),
            "payer_name": payer_name(team.payer), "pool_balance": token_balance(team),
            "period_end": _period_end(team),  # the pool's tokens expire then
            "projects": list(team.projects.order_by("pk").values_list("project_ref", flat=True))}
    if is_payer:
        body["own_name"] = team.own_name
        body["max_members"] = team_service.max_members(team)
        members = list(team.members.select_related("user").order_by("created_at", "pk"))
        # Never the account's primary address: the payer only learns what they typed themselves.
        invited = team_service.invited_addresses(team, [row.user_id for row in members])
        body["members"] = [
            {"user_id": row.user_id, "name": row.user.get_full_name() or "", "email": invited[row.user_id]}
            for row in members]
        body["invitations"] = [
            {"id": row.pk, "email": row.email, "created_at": row.created_at.isoformat()}
            for row in team.invitations.filter(status=team_service.PENDING).order_by("created_at", "pk")]
    return body


def _received(row):
    team = row.invitation.team
    return {"id": row.invitation.pk, "team_name": team_service.team_name(team),
            "payer_name": payer_name(team.payer), "can_accept": row.can_accept,
            "period_end": _period_end(team)}


@require_GET
@_team_api
def overview(request):
    team = team_service.team_of(request.user)
    return {"team": _team_body(request.user, team) if team else None,
            "invitations": [_received(row) for row in team_service.open_invitations_for(request.user)]}


def _body_field(request, key, missing=None):
    """One field of the JSON body; ``missing`` also for a malformed body. The service refuses unusable values."""
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return missing
    return data.get(key, missing) if isinstance(data, dict) else missing


@csrf_protect
@require_POST
@_team_api
def invitations(request):
    team = team_service.team_of(request.user)
    return team_service.invite(team, request.user, _body_field(request, "email")), 202


@csrf_protect
@require_POST
@_team_api
def rename(request):
    team = team_service.team_of(request.user)
    # ``null`` clears the own name, so an absent field or a broken body must not read as it.
    team = team_service.rename(team, request.user, _body_field(request, "name", missing=False))
    return {"name": team_service.team_name(team), "own_name": team.own_name}


@csrf_protect
@require_http_methods(["DELETE"])
@_team_api
def invitation(request, invitation_id):
    team_service.withdraw(team_service.team_of(request.user), request.user, invitation_id)
    return {"status": "withdrawn"}


@csrf_protect
@require_POST
@_team_api
def accept(request, invitation_id):
    team_service.accept(request.user, invitation_id)
    return {"status": "accepted"}


@csrf_protect
@require_POST
@_team_api
def decline(request, invitation_id):
    team_service.decline(request.user, invitation_id)
    return {"status": "declined"}


@csrf_protect
@require_http_methods(["DELETE"])
@_team_api
def member(request, user_id):
    team_service.remove_member(team_service.team_of(request.user), request.user, user_id)
    return {"status": "removed"}


@csrf_protect
@require_POST
@_team_api
def leave(request):
    team_service.leave(request.user)
    return {"status": "left"}


@csrf_protect
@require_http_methods(["PUT", "DELETE"])
@_team_api
def binding(request, project_ref):
    bound = request.method == "PUT"
    change = team_service.bind if bound else team_service.unbind
    change(team_service.team_of(request.user), request.user, project_ref)
    return {"project_ref": project_ref, "bound": bound}


def _requested_refs(value):
    """The distinct project references of a comma separated list, in their order."""
    refs = value.split(",") if value else []
    if len(refs) > _MAX_SOURCES:
        raise team_service.TeamError("too_many_projects", 400)
    for ref in refs:
        team_service.checked_project_ref(ref)
    return list(dict.fromkeys(refs))


def _source(user, project_ref):
    paying = team_service.paying_source(user, project_ref)
    if paying.source == team_service.OWN_ACCOUNT:
        return {"source": team_service.OWN_ACCOUNT, "balance": None}
    if paying.team:
        pool = token_balance(paying.team)
        if pool > 0:  # an empty pool makes the guard fall back to own tokens
            return {"source": team_service.TEAM_POOL, "balance": pool}
    return {"source": team_service.OWN_TOKENS, "balance": token_balance(user)}


@require_GET
@_team_api
def sources(request):
    refs = _requested_refs(request.GET.get("projects", ""))
    team = team_service.team_of(request.user)
    bound = set(team.projects.filter(project_ref__in=refs).values_list("project_ref", flat=True)) if team else set()
    # For one user the source depends only on whether the project is bound, so each case is asked once.
    cases, result = {}, {}
    for ref in refs:
        case = ref in bound
        if case not in cases:
            cases[case] = _source(request.user, ref)
        result[ref] = cases[case]
    return {"sources": result}
