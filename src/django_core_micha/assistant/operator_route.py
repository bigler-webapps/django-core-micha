"""Server-authorized dispatch onto the operator route.

The committed operator route came from the removed revisioned policy, so no route can be resolved at
present; an app-owned grant is refused (or ignored when it is not required) until the route is rebuilt on the
central ``operator_subscription`` switch.
"""
from dataclasses import dataclass

from django.conf import settings

from .hooks import _hook


@dataclass(frozen=True)
class OperatorRouteGrant:
    revision: str
    required: bool = True


class OperatorRouteUnavailable(ValueError):
    pass


def grant_for(chat, user):
    """Call the app-owned hook only; request and persisted selections are irrelevant."""
    if not hasattr(settings, "DCM_ASSISTANT_OPERATOR_ROUTE"):
        return None
    try:
        value = _hook("OPERATOR_ROUTE")(chat, user)
    except Exception as exc:
        raise OperatorRouteUnavailable from exc
    if value is None:
        return None
    if type(value) is not OperatorRouteGrant or not isinstance(value.revision, str) or not isinstance(value.required, bool):
        raise OperatorRouteUnavailable
    return value


def resolve_operator_route(user, grant, effort=None):
    """No committed operator route exists any more."""
    raise OperatorRouteUnavailable


def operator_resolution(chat, user, *, effort=None):
    grant = grant_for(chat, user)
    if grant is None:
        return None, None
    try:
        return resolve_operator_route(user, grant, effort), grant
    except OperatorRouteUnavailable:
        if grant.required:
            raise
        return None, None


def recheck_operator_turn(turn, user):
    """Return a new authorized route, ordinary fallback, or raise for a required grant."""
    resolved, _grant = operator_resolution(turn.chat, user, effort=turn.effort)
    if resolved is not None:
        return resolved
    if turn.operator_route_required:
        raise OperatorRouteUnavailable
    return None
