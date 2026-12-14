"""Trusted, workload-scoped masking capability and exclusions."""
import json
from dataclasses import dataclass

from django.conf import settings
from django.utils.module_loading import import_string

from .masking_detector import MaskingError

STANDARD, CONTEXT, CAPABILITY_SCHEMA = "standard", "context", 1
SUBSCRIPTION_ROUTE, SUBSCRIPTION_SUPPORT = "claude_cli", 1
WORKLOAD_ROUTES = {"chat": ("openai_api", "anthropic_api", SUBSCRIPTION_ROUTE),
                   "completion": ("openai_api", "anthropic_api", SUBSCRIPTION_ROUTE), "mcp": ("mcp",)}
# Routes a declaration that omits `routes` covers. The subscription route is never implicit.
IMPLICIT_ROUTES = {"chat": ("openai_api", "anthropic_api"),
                   "completion": ("openai_api", "anthropic_api"), "mcp": ("mcp",)}


@dataclass(frozen=True)
class WorkloadMasking:
    ready: bool = False
    mode: str = STANDARD
    exclusions_reviewed: bool = False
    # None: the paid API routes (and MCP) of the workload, never the subscription route.
    # A tuple: only these routes are ready; `claude_cli` is ready only when named here.
    routes: object = None
    # Optional per-route modes as ((route, mode), ...); a route not listed uses `mode`.
    route_modes: object = ()
    # The subscription route additionally needs the app to declare this support version.
    subscription_support: int = 0


@dataclass(frozen=True)
class MaskingCapability:
    schema: int
    app_id: str
    environment: str
    workloads: dict


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def parse_structured(text):
    """Return (value, True) for serialized JSON objects and arrays, else (text, False)."""
    if not isinstance(text, str):
        return text, False
    try:
        parsed = json.loads(text, object_pairs_hook=_unique_pairs)
    except (ValueError, TypeError):
        return text, False
    return (parsed, True) if isinstance(parsed, (dict, list)) else (text, False)


def validate_exclusions(exclusions):
    if not isinstance(exclusions, (tuple, list)):
        raise MaskingError("invalid_masking_input")
    if any(not isinstance(path, tuple) or any(not isinstance(p, str) or not p for p in path)
           for path in exclusions) or len(set(exclusions)) != len(exclusions):
        raise MaskingError("invalid_masking_input")
    return tuple(exclusions)


def is_excluded(path, exclusions):
    return any(len(exclusion) <= len(path) and path[:len(exclusion)] == exclusion
               for exclusion in exclusions)


def _resolve(workload, route):
    capability = getattr(settings, "DCM_ASSISTANT_MASKING_CAPABILITY", None)
    if capability is None:
        return None, "capability_missing"
    try:
        if isinstance(capability, str):
            capability = import_string(capability)
        if callable(capability):
            capability = capability()
        if type(capability) is not MaskingCapability or type(capability.schema) is not int or capability.schema != CAPABILITY_SCHEMA or not isinstance(capability.workloads, dict):
            return None, "capability_invalid"
        app = getattr(settings, "DCM_AI_POLICY_APP_ID", None)
        environment = getattr(settings, "DCM_AI_POLICY_ENVIRONMENT", None)
        if not isinstance(app, str) or not app or not isinstance(environment, str) or not environment or capability.app_id != app or capability.environment != environment:
            return None, "target_mismatch"
        if workload not in WORKLOAD_ROUTES:
            return None, "workload_unknown"
        if workload not in capability.workloads:
            return None, "workload_undeclared"
        if route not in WORKLOAD_ROUTES[workload]:
            return None, "route_unsupported"
        entry = capability.workloads[workload]
        if type(entry) is not WorkloadMasking:
            return None, "capability_invalid"
        if entry.routes is not None:
            if (not isinstance(entry.routes, tuple) or not entry.routes
                    or any(r not in WORKLOAD_ROUTES[workload] for r in entry.routes)):
                return None, "capability_invalid"
            if route not in entry.routes:
                return None, "route_unsupported"
        elif route not in IMPLICIT_ROUTES[workload]:
            return None, "route_unsupported"
        route_modes = entry.route_modes
        if (not isinstance(route_modes, tuple)
                or any(type(pair) is not tuple or len(pair) != 2 or pair[0] not in WORKLOAD_ROUTES[workload]
                       or pair[1] not in (STANDARD, CONTEXT) for pair in route_modes)
                or len({pair[0] for pair in route_modes}) != len(route_modes)
                or (entry.routes is not None and any(pair[0] not in entry.routes for pair in route_modes))
                or (entry.routes is None and any(pair[0] not in IMPLICIT_ROUTES[workload] for pair in route_modes))):
            return None, "capability_invalid"
        if type(entry.subscription_support) is not int:
            return None, "capability_invalid"
        if entry.ready is not True:
            return None, "not_ready"
        if route == SUBSCRIPTION_ROUTE and entry.subscription_support != SUBSCRIPTION_SUPPORT:
            return None, "subscription_unsupported"
        mode = dict(route_modes).get(route, entry.mode)
        if entry.mode not in (STANDARD, CONTEXT) or mode not in (STANDARD, CONTEXT) or (
                workload == "completion" and mode == CONTEXT and route != SUBSCRIPTION_ROUTE):
            return None, "mode_unsupported"
        if mode == CONTEXT and entry.exclusions_reviewed is not True:
            return None, "exclusions_unreviewed"
        return mode, None
    except Exception:
        return None, "capability_invalid"


def resolve_workload_mode(workload, route):
    mode, reason = _resolve(workload, route)
    if reason:
        raise MaskingError("masking_capability_unavailable")
    return mode


def masking_capability_report(workload, route):
    from .masking_contract import MODES, masking_contract
    try:
        contract = masking_contract()
    except Exception:
        contract = "invalid"
    mode, reason = (None, "contract_not_modes") if contract != MODES else _resolve(workload, route)
    # `ready` is technical capability only. The subscription route also needs a trusted per-call
    # grant (see subscription_route), which this report never evaluates or implies.
    result = {"schema": CAPABILITY_SCHEMA, "contract": contract, "workload": workload,
              "route": route, "mode": mode, "ready": reason is None, "reason": reason}
    if route == SUBSCRIPTION_ROUTE:
        result["grant_required"] = True  # the report shape of every other route is unchanged
    return result


def scoped_masking_capabilities():
    """Report verified local workload and route support without app-owned rules.

    Readiness is evaluated anew for each route. This is a technical report,
    not evidence that a particular user has a subscription grant.
    """
    app = getattr(settings, "DCM_AI_POLICY_APP_ID", None)
    environment = getattr(settings, "DCM_AI_POLICY_ENVIRONMENT", None)
    reports = [masking_capability_report(workload, route)
               for workload, routes in WORKLOAD_ROUTES.items() for route in routes]
    return {"schema": CAPABILITY_SCHEMA, "app_id": app, "environment": environment,
            "workloads": reports}
