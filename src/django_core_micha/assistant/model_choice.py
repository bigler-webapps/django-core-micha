"""The models a user may choose and the workload a chosen model runs on.

Models come only from the central release of the configuration state. A model of the ``claude`` family runs
on the subscription route (``claude_cli``) while that route is open to the user, otherwise on the API driver
of its family. The route is decided on every call; nothing of it is cached on a chat.
"""
from dataclasses import replace

from django_core_micha.ai_policy import app_config
from django_core_micha.ai_policy.resolver import ResolvedWorkload, resolve_workload

from . import subscription_route
from .credentials import subscription_credential

SUBSCRIPTION_FAMILY = "claude"
SUBSCRIPTION_SOURCE = "subscription"


def _released_row(model, effort):
    row = next((item for item in app_config.models() if item["id"] == model), None)
    if row is None:
        raise ValueError("model_not_released")
    if effort is not None and effort not in row["efforts"]:
        raise ValueError("invalid_selection")
    return row


def _subscription_workload(item, effort):
    """A claude-family model on the subscription route: no API credential of the provider account is involved."""
    effort = effort or item["default_effort"]
    if effort not in item["efforts"]:
        raise ValueError("invalid_selection")
    row = {"id": item["id"], "driver": subscription_route.DRIVER, "model": item["id"],
           "efforts": list(item["efforts"]), "default_effort": item["default_effort"],
           "source_id": SUBSCRIPTION_SOURCE, "provider": SUBSCRIPTION_FAMILY}
    return ResolvedWorkload(row=row, source_id=SUBSCRIPTION_SOURCE, source_label=SUBSCRIPTION_SOURCE,
                            driver=subscription_route.DRIVER, model=item["id"], effort=effort,
                            credential=subscription_credential(), billing_source="subscription", revision=None,
                            standard=False, provider=SUBSCRIPTION_FAMILY)


def _for_model(user, item, effort, route_open):
    # Without a subscription token the subscription variant does not apply: the API route is used.
    if route_open and item["family"] == SUBSCRIPTION_FAMILY and subscription_credential():
        return _subscription_workload(item, effort)
    return resolve_workload(user, model=item["id"], effort=effort)


def _default_workload(user, effort, route_open):
    """The default model first, then the other released models in the state's order, as the first that resolves."""
    default = app_config.default_model()
    for item in sorted(app_config.models(), key=lambda row: row["id"] != default):
        try:
            workload = _for_model(user, item, None, route_open)
        except ValueError:
            continue
        if effort is None:
            return workload
        if effort not in item["efforts"]:
            raise ValueError("invalid_selection")
        return replace(workload, effort=effort)
    raise ValueError("unavailable")


def resolve(user, model=None, effort=None, *, chat=None):
    """The workload of a released model (the default model without one); ``ValueError(<code>)`` otherwise.

    ``chat`` is the chat the call works for: the app's subscription rule of that chat narrows the route.
    """
    route_open = subscription_route.route_open(user, chat)
    if model is None:
        return _default_workload(user, effort, route_open)
    return _for_model(user, _released_row(model, effort), effort, route_open)


def validate_selection(user, model, effort, *, chat=None):
    """Check a model and effort choice before any provider call; returns the workload it resolves to."""
    return resolve(user, model, effort, chat=chat)


def released_models(user, *, chat=None):
    """The released models this user can run (credential configured), each with the route it would take."""
    route_open = subscription_route.route_open(user, chat)
    offered = []
    for item in app_config.models():
        try:
            workload = _for_model(user, item, None, route_open)
        except ValueError:
            continue
        offered.append({**item, "provider": workload.provider, "driver": workload.driver,
                        "route": "subscription" if workload.driver == subscription_route.DRIVER else "api"})
    return offered


def default_selection(user, offered=None, *, chat=None):
    """``{"model", "effort"}`` of the state's default model, or ``None`` when nothing can be offered.

    ``offered`` is the result of ``released_models(user)`` when the caller already holds it.
    """
    offered = released_models(user, chat=chat) if offered is None else offered
    if not offered:
        return None
    default = app_config.default_model()
    row = next((item for item in offered if item["id"] == default), offered[0])
    return {"model": row["id"], "effort": row["default_effort"]}
