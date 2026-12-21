"""Live project, group and action grant validation for MCP connections."""

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .hooks import EFFECT_PROPOSE, registered_tools
from .models import MCPAccessToken, MCPAuthorizationCode, MCPConnection, MCPRefreshToken
from .mcp_oauth import (
    ACCESS_TOKEN_TTL,
    AUTHORIZATION_CODE_TTL,
    REFRESH_TOKEN_TTL,
    MAX_SCOPE_CHOICES,
    MCPError,
    _CODE_CHALLENGE,
    _CODE_VERIFIER,
    configuration,
    redirect_allowed,
    resource_matches,
)


@dataclass
class MCPActionContext:
    """Chat-compatible context bound to the project's approved external grant."""

    pk: object
    scope: str
    owner: object
    group_grants: list
    allowed_objects: dict = field(default_factory=dict)
    effect_grants: list = field(default_factory=lambda: ["read"])
    grant_revision: int = 0
    archived_at: object = None

    @property
    def owner_id(self):
        return getattr(self.owner, "pk", None)

    @property
    def id(self):
        return self.pk


def _scope_hook():
    from .hooks import _hook
    callback = _hook("MCP_SCOPE_CHOICES")
    if callback is None:
        raise MCPError("scope_unavailable")
    return callback


def scope_choices(user):
    from .hooks import can_access_scope
    try:
        raw = _scope_hook()(user)
        if not isinstance(raw, (list, tuple)) or len(raw) > MAX_SCOPE_CHOICES:
            raise ValueError
        result, seen = [], set()
        for item in raw:
            if (not isinstance(item, dict) or set(item) != {"id", "label"}
                    or not isinstance(item["id"], str) or not 1 <= len(item["id"]) <= 255
                    or not isinstance(item["label"], str) or not 1 <= len(item["label"]) <= 160
                    or item["id"] in seen):
                raise ValueError
            seen.add(item["id"])
            if can_access_scope(user, item["id"]):
                result.append({"id": item["id"], "label": item["label"]})
        return result
    except MCPError:
        raise
    except Exception:
        raise MCPError("scope_unavailable") from None


def _scope_is_eligible(user, project_id):
    if not isinstance(project_id, str) or not project_id:
        return False
    try:
        return any(choice["id"] == project_id for choice in scope_choices(user))
    except MCPError:
        return False


def _action_context(user, project_id, connection_id=None, group_ids=None, object_selection=None, effects=None):
    context = MCPActionContext(
        pk=connection_id,
        scope=project_id,
        owner=user,
        group_grants=list(group_ids or []),
        effect_grants=sorted(effects) if effects is not None else ["read"],
    )
    if object_selection is not None:
        from .group_grants import catalogue_with_scopes, effective_objects
        try:
            result = catalogue_with_scopes(context, user)
            if result is None:
                raise ValueError
            groups, scopes = result
            active = {g.get("object_scope") for g in groups
                      if g["id"] in context.group_grants
                      and any(m["available"] for m in g["members"])}
            context.allowed_objects = {
                key: value if key in active else frozenset()
                for key, value in effective_objects(object_selection, scopes).items()
            }
        except Exception:
            raise MCPError("catalogue_unavailable") from None
    return context


def group_catalogue(user, project_id, connection_id=None, group_ids=None, effects=None):
    from .group_grants import catalogue
    context = _action_context(user, project_id, connection_id, group_ids, effects=effects)
    try:
        groups = catalogue(context, user)
    except Exception:
        raise MCPError("catalogue_unavailable") from None
    if groups is None:
        raise MCPError("catalogue_unavailable")
    return context, groups


def catalogue_scopes(user, project_id):
    from .group_grants import catalogue_with_scopes
    try:
        result = catalogue_with_scopes(_action_context(user, project_id), user)
        if result is None:
            raise ValueError
        return result[1]
    except Exception:
        raise MCPError("catalogue_unavailable") from None


def display_object_scopes(user, project_id):
    _, groups, _ = action_catalogue(user, project_id)
    referenced = {group.get("object_scope") for group in groups}
    return [scope for scope in catalogue_scopes(user, project_id) if scope["id"] in referenced]


def proposals_offered(user, project_id):
    """Whether the project offers any `propose` tool over MCP, for the consent page."""
    _, _, actions = action_catalogue(user, project_id)
    return any(item["tool"].effect == EFFECT_PROPOSE for item in actions.values())


def display_groups(user, project_id):
    _, groups, actions = action_catalogue(user, project_id)
    result = []
    for group in groups:
        members = [
            {"id": member["id"], "label": member["label"], "available": True}
            for member in group["members"] if member["available"] and any(
                name in actions and group["id"] in actions[name]["group_ids"]
                for name in member["tools"]
            )
        ]
        # Empty groups remain selectable under consent_snapshot's contract.
        entry = {"id": group["id"], "label": group["label"], "members": members}
        if "object_scope" in group:
            entry["object_scope"] = group["object_scope"]
        result.append(entry)
    return result

def _mcp_action_allowlist():
    from .mcp_oauth import _TOOL_NAME
    raw = getattr(settings, "DCM_ASSISTANT_MCP_ACTIONS", ())
    if not isinstance(raw, (list, tuple)) or len(raw) > 100:
        raise MCPError("configuration_error")
    if (any(not isinstance(name, str) or not _TOOL_NAME.fullmatch(name) for name in raw)
            or len(set(raw)) != len(raw)):
        raise MCPError("configuration_error")
    return set(raw)


def _schema_hash(tool):
    payload = {"name": tool.name, "label": tool.label,
               "description": tool.description, "input_schema": tool.input_schema}
    if tool.effect != "read":
        # A read tool keeps its pre-effect hash, so existing read-only consents stay valid.
        payload["effect"] = tool.effect
    try:
        canonical = json.dumps(payload,
            ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        raise MCPError("catalogue_unavailable") from None
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def action_catalogue(user, project_id, connection_id=None, group_ids=None, effects=None):
    """Actions the project offers over MCP; `effects` limits them to the granted effects (None: all)."""
    from .group_grants import validate_catalogue
    context, raw_groups = group_catalogue(user, project_id, connection_id, group_ids, effects)
    try:
        groups = validate_catalogue(raw_groups)
        tools = registered_tools(context)
        allowed_names = _mcp_action_allowlist()
        members_of = {}
        for group in groups:
            for member in group["members"]:
                if member["available"]:
                    for name in member["tools"]:
                        members_of.setdefault(name, set()).add(group["id"])
        result = {}
        for tool in tools:
            if tool.name not in allowed_names or (effects is not None and tool.effect not in effects):
                continue
            group_ids_for_tool = sorted(members_of.get(tool.name, set()))
            if group_ids_for_tool:
                result[tool.name] = {
                    "tool": tool,
                    "group_ids": group_ids_for_tool,
                    "schema_hash": _schema_hash(tool),
                }
        return context, groups, result
    except MCPError:
        raise
    except Exception:
        raise MCPError("catalogue_unavailable") from None


def consent_effects(raw):
    """Effects named with a consent; anything invalid or empty is refused."""
    from .group_grants import normalize_effects
    try:
        return normalize_effects(raw)
    except ValueError:
        raise MCPError("invalid_request") from None


def consent_snapshot(user, project_id, requested_group_ids, effects):
    if not _scope_is_eligible(user, project_id):
        raise MCPError("invalid_request")
    if (not isinstance(requested_group_ids, list) or len(requested_group_ids) > 100
            or any(not isinstance(item, str) for item in requested_group_ids)
            or len(set(requested_group_ids)) != len(requested_group_ids)):
        raise MCPError("invalid_request")
    _, groups, actions = action_catalogue(user, project_id, group_ids=requested_group_ids,
                                          effects=frozenset(effects))
    if not set(requested_group_ids) <= {group["id"] for group in groups}:
        raise MCPError("invalid_request")
    selected = sorted(requested_group_ids)
    snapshots = {}
    for name, item in actions.items():
        matching = sorted(set(item["group_ids"]) & set(selected))
        if matching:
            snapshots[name] = {"group_ids": matching, "schema_hash": item["schema_hash"]}
    return selected, snapshots


def consent_object_selection(user, project_id, selected_group_ids, raw):
    from .group_grants import normalize_object_selection
    _, groups, _ = action_catalogue(user, project_id, group_ids=selected_group_ids)
    selected = set(selected_group_ids)
    referenced = {group.get("object_scope") for group in groups if group["id"] in selected}
    all_scopes = catalogue_scopes(user, project_id)
    scopes = [scope for scope in all_scopes if scope["id"] in referenced]
    try:
        raw = {} if raw is None else raw
        if not isinstance(raw, dict) or set(raw) - {scope["id"] for scope in all_scopes}:
            raise ValueError("invalid_selection")
        normalized = normalize_object_selection({k: v for k, v in raw.items() if k in referenced}, scopes)
    except (ValueError, TypeError):
        raise MCPError("invalid_request") from None
    return {scope["id"]: normalized.get(scope["id"], []) for scope in scopes}


def _connection_and_user(connection_id, expected_user_id=None):
    from .hooks import can_access_scope
    try:
        config = configuration()
        connection = MCPConnection.objects.filter(pk=connection_id).first()
        if (connection is None or connection.revoked_at is not None
                or (expected_user_id is not None and connection.user_id != expected_user_id)
                or connection.app_id != config["app_id"]
                or connection.environment != config["environment"]
                or connection.client_id not in config["clients"]):
            raise MCPError("access_lost")
        user = get_user_model()._default_manager.filter(pk=connection.user_id).first()
        if (user is None or not getattr(user, "is_active", False)
                or not _scope_is_eligible(user, connection.project_id)
                or not can_access_scope(user, connection.project_id)):
            raise MCPError("access_lost")
        return connection, user
    except MCPError:
        raise
    except Exception:
        raise MCPError("access_lost") from None


def digest_credential(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def validate_access_token(raw_token):
    import re
    if not isinstance(raw_token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", raw_token):
        raise MCPError("invalid_token")
    try:
        config = configuration()
        token = MCPAccessToken.objects.filter(token_digest=digest_credential(raw_token)).first()
        if (token is None or token.expires_at <= timezone.now()
                or token.audience != config["resource"]):
            raise MCPError("invalid_token")
        connection, user = _connection_and_user(token.connection_id)
        token.connection = connection
        return token, user
    except MCPError:
        raise
    except Exception:
        raise MCPError("invalid_token") from None


def issue_authorization_code(user, client_id, redirect_uri, challenge, project_id, group_ids,
                             object_selection=None, effects=("read",)):
    config = configuration()
    client = config["clients"].get(client_id)
    if client is None or not redirect_allowed(client, redirect_uri) or not _CODE_CHALLENGE.fullmatch(challenge or ""):
        raise MCPError("invalid_request")
    granted_effects = consent_effects(effects)
    selected, actions = consent_snapshot(user, project_id, group_ids, granted_effects)
    selection = consent_object_selection(user, project_id, selected, object_selection)
    raw_code = secrets.token_urlsafe(32)
    with transaction.atomic():
        connection = MCPConnection.objects.create(
            user=user,
            app_id=config["app_id"],
            environment=config["environment"],
            client_id=client_id,
            project_id=project_id,
            group_ids=selected,
            effects=granted_effects,
            object_grants=selection,
            actions=actions,
        )
        MCPAuthorizationCode.objects.create(
            code_digest=digest_credential(raw_code),
            connection=connection,
            client_id=client_id,
            redirect_uri=redirect_uri,
            code_challenge=challenge,
            audience=config["resource"],
            expires_at=timezone.now() + timedelta(seconds=AUTHORIZATION_CODE_TTL),
        )
    return raw_code


@transaction.atomic
def redeem_authorization_code(*, raw_code, client_id, redirect_uri, verifier, resource):
    import re
    if not isinstance(raw_code, str) or not 40 <= len(raw_code) <= 128:
        return None
    try:
        config = configuration()
        code = (MCPAuthorizationCode.objects.select_for_update()
                .filter(code_digest=digest_credential(raw_code)).first())
        if code is None or code.redeemed_at is not None:
            return None
        code.redeemed_at = timezone.now()
        code.save(update_fields=("redeemed_at",))
        client = config["clients"].get(client_id)
        if (client is None or not redirect_allowed(client, redirect_uri)
                or not _CODE_VERIFIER.fullmatch(verifier or "") or code.expires_at <= timezone.now()
                or client_id != code.client_id or redirect_uri != code.redirect_uri
                or not resource_matches(resource, config["resource"]) or code.audience != config["resource"]):
            return None
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        challenge = challenge.decode("ascii").rstrip("=")
        if not hmac.compare_digest(challenge, code.code_challenge):
            return None
        connection, _user = _connection_and_user(code.connection_id)
        return _issue_token_pair(connection, config["resource"])
    except Exception:
        return None


def _issue_token_pair(connection, audience):
    access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    now = timezone.now()
    MCPAccessToken.objects.create(token_digest=digest_credential(access), connection=connection,
                                  audience=audience, expires_at=now + timedelta(seconds=ACCESS_TOKEN_TTL))
    MCPRefreshToken.objects.create(token_digest=digest_credential(refresh), connection=connection,
                                   audience=audience, expires_at=now + timedelta(seconds=REFRESH_TOKEN_TTL))
    return access, refresh


@transaction.atomic
def refresh_access_token(*, raw_token, client_id, resource):
    import re
    if not isinstance(raw_token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", raw_token):
        return None
    config = configuration()
    token = MCPRefreshToken.objects.filter(token_digest=digest_credential(raw_token)).first()
    if token is None:
        return None
    # Serialize all rotations and replay handling for the same connection.
    connection = MCPConnection.objects.select_for_update().get(pk=token.connection_id)
    token = MCPRefreshToken.objects.select_for_update().get(pk=token.pk)
    now = timezone.now()
    if token.consumed_at is not None:
        MCPRefreshToken.objects.filter(connection=connection, consumed_at__isnull=True).update(consumed_at=now)
        return None
    if (token.expires_at <= now or connection.client_id != client_id
            or token.audience != config["resource"]
            or (resource is not None and not resource_matches(resource, token.audience))):
        return None
    try:
        connection, _user = _connection_and_user(connection.pk)
    except MCPError:
        return None
    token.consumed_at = now
    token.save(update_fields=("consumed_at",))
    return _issue_token_pair(connection, token.audience)


def _current_action(connection, user, name):
    from .group_grants import stored_effects
    consented = connection.actions.get(name) if isinstance(connection.actions, dict) else None
    if (not isinstance(consented, dict) or not isinstance(consented.get("group_ids"), list)
            or not isinstance(consented.get("schema_hash"), str)):
        return None
    _, groups, actions = action_catalogue(
        user, connection.project_id, connection.pk, connection.group_ids,
        effects=stored_effects(connection.effects),
    )
    current = actions.get(name)
    if current is None or current["schema_hash"] != consented["schema_hash"]:
        return None
    matching = (set(consented["group_ids"]) & set(connection.group_ids)
                & set(current["group_ids"]))
    return {**current, "group_ids": sorted(matching)} if matching else None


def available_actions(connection_id, user_id):
    connection, user = _connection_and_user(connection_id, user_id)
    if not isinstance(connection.actions, dict):
        raise MCPError("access_lost")
    result = {}
    for name in connection.actions:
        action = _current_action(connection, user, name)
        if action is not None:
            result[name] = action["tool"]
    return connection, user, result
