"""Server-authorized dispatch onto the policy's private operator route."""
from dataclasses import dataclass

from django.conf import settings

from django_core_micha.ai_policy.policy import DRIVER_PROVIDERS, current_policy, operator_chat_route
from django_core_micha.ai_policy.resolver import (ResolvedWorkload, credential_setting,
    source_available, source_config, source_eligible, source_label)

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


def _route_matches(turn, route):
    model = route.get("model_id")
    if model is None:
        state = current_policy()
        family = next((item for item in (state.families if state else [])
                       if item["source_id"] == route["source_id"]
                       and item["provider"] == route["provider"] and item["family"] == route["family"]), None)
        model = family["model_id"] if family else None
    return (turn.source_id, turn.model, turn.provider, turn.family) == (
        route["source_id"], model, route["provider"], route["family"])


def resolve_operator_route(user, grant, effort=None):
    """Resolve the committed route without admitting it to ordinary family selection."""
    route = operator_chat_route()
    state = current_policy()
    if not route or not state or str(route["revision"]) != grant.revision:
        raise OperatorRouteUnavailable
    source = route["source_id"]
    config = source_config(source) or {}
    driver = config.get("driver")
    if DRIVER_PROVIDERS.get(driver) != route["provider"]:
        raise OperatorRouteUnavailable
    family = next((item for item in state.families or [] if item["provider"] == route["provider"]
                   and item["family"] == route["family"]
                   and (route["contract_version"] != 1 or item["source_id"] == source)), None)
    if not family:
        raise OperatorRouteUnavailable
    model = family["model_id"] if route["contract_version"] == 1 else route["model_id"]
    row = {"source_id": source, "model": model, "driver": driver,
           "provider": route["provider"], "family": route["family"], "billing": "managed"}
    if driver == "claude_cli" and getattr(state, "access", None):
        row["grant_revision"] = grant.revision
    if not family or "chat" not in family["capabilities"] or not source_eligible(user, row) or not source_available(row):
        raise OperatorRouteUnavailable
    setting_name = credential_setting(config)
    credential = getattr(settings, setting_name, "") if isinstance(setting_name, str) else ""
    if not row.get("grant_revision") and not credential:
        raise OperatorRouteUnavailable
    efforts = list(family.get("efforts") or ["medium"])
    if effort is not None and effort not in efforts:
        raise OperatorRouteUnavailable
    selected_effort = effort if effort is not None else efforts[0]
    row.update({"source_label": source_label(row), "capabilities": list(family["capabilities"]), "efforts": efforts,
                "policy_revision": state.revision})
    return ResolvedWorkload(row=row, source_id=source, source_label=row["source_label"], driver=driver,
        model=model, effort=selected_effort, credential=credential,
        billing_source=str(config.get("billing_source") or "managed"), revision=state.revision,
        standard=False, provider=route["provider"], family=route["family"],
        capabilities=tuple(row["capabilities"]))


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
    try:
        resolved, grant = operator_resolution(turn.chat, user, effort=turn.effort)
    except OperatorRouteUnavailable:
        raise
    if resolved is not None:
        if not _route_matches(turn, {"source_id": resolved.source_id, "model_id": resolved.model,
                                     "provider": resolved.provider, "family": resolved.family}):
            raise OperatorRouteUnavailable
        return resolved
    if turn.operator_route_required:
        raise OperatorRouteUnavailable
    return None
