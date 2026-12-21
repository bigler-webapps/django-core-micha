"""Execution boundary and argument binding for externally granted MCP actions."""

import json

from asgiref.sync import sync_to_async
from django.conf import settings

from . import disclosure as disclosure_module
from .disclosure import DisclosureSession, contains_protected
from .drivers.base import DriverError, invoke_tool
from .mcp_actions import _action_context, _connection_and_user, _current_action
from .mcp_oauth import MAX_TOOL_ARGUMENT_BYTES, MAX_TOOL_CITATION_BYTES, MCPError


def _validate_arguments(arguments, project_id, group_ids):
    if not isinstance(arguments, dict):
        raise MCPError("invalid_arguments")
    try:
        encoded = json.dumps(arguments, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode("utf-8")
        if len(encoded) > MAX_TOOL_ARGUMENT_BYTES:
            raise ValueError
    except (TypeError, ValueError):
        raise MCPError("invalid_arguments") from None
    allowed_groups = set(group_ids)

    def walk(value, depth=0):
        if depth > 16:
            raise MCPError("invalid_arguments")
        if isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str):
                    raise MCPError("invalid_arguments")
                normalized = key.lower().replace("-", "_").replace(" ", "_")
                compact = normalized.replace("_", "")
                if compact in {"project", "projectid", "scope", "scopeid"} and item != project_id:
                    raise MCPError("invalid_arguments")
                if compact in {"group", "groupid"} and (
                        not isinstance(item, str) or item not in allowed_groups):
                    raise MCPError("invalid_arguments")
                if compact in {"groupids", "groups"}:
                    if (not isinstance(item, list)
                            or any(not isinstance(group, str) or group not in allowed_groups
                                   for group in item)):
                        raise MCPError("invalid_arguments")
                walk(item, depth + 1)
        elif isinstance(value, list):
            for item in value:
                walk(item, depth + 1)

    walk(arguments)
    return arguments


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


async def _mask_egress(value, disclosure, tool=None, surface="content"):
    """Apply each configured protection profile to all output, including citations."""
    from .masking import mask_value
    from .masking_contract import MODES, masking_contract, selection_contract
    from .masking_modes import CONTEXT, validate_exclusions
    from .masking_selected import mask_selected, rules_overlap, selected_present
    try:
        contract = masking_contract()
        mode = disclosure.mode() if contract == MODES else None
        if mode == CONTEXT:
            await disclosure.recheck()
        else:
            value = await disclosure.prepare(value)
        original = value
        serialized = False
        if isinstance(value, str):
            try:
                parsed = json.loads(value, object_pairs_hook=_unique_object)
                if isinstance(parsed, (dict, list)):
                    value, serialized = parsed, True
            except (ValueError, TypeError):
                pass
        if mode == CONTEXT:
            selections = getattr(tool, "masking", ())
            if len(selections) != 1:
                raise ValueError
            selection = selections[0]
            value = await disclosure.mask_surface(
                value, category=selection.category, rules=getattr(selection, surface),
                exclusions=getattr(selection, "exclude_" + surface),
            )
        elif selection_contract(contract):
            selections = getattr(tool, "masking", ())
            if any(rules_overlap(getattr(a, surface), getattr(b, surface))
                   for i, a in enumerate(selections) for b in selections[i + 1:]):
                raise ValueError
            changed = False
            for selection in selections:
                rules = getattr(selection, surface)
                if contract == MODES:
                    exclusions = validate_exclusions(getattr(selection, "exclude_" + surface))
                    if any(rules_overlap({path: None}, rules) for path in exclusions):
                        raise ValueError
                if not rules or not selected_present(value, rules):
                    continue
                _, profile = await sync_to_async(disclosure_module._profile)(selection.category)
                if contract == MODES:
                    value, _ = await mask_selected(value, profile, rules=rules,
                                                   exclusions=getattr(selection, "exclude_" + surface),
                                                   strict=True)
                else:
                    value, _ = await mask_selected(value, profile, rules=rules)
                changed = True
            if not changed:
                value, serialized = original, False
        else:
            categories = getattr(settings, "DCM_ASSISTANT_PROTECTED_CATEGORIES", {})
            if not isinstance(categories, dict) or not categories:
                raise ValueError
            for category in categories:
                config, profile = await sync_to_async(disclosure_module._profile)(category)
                fields = dict(config.fields or {})
                if surface == "content":
                    for path in getattr(tool, "static_text", ()):
                        fields.setdefault(path, "static_text")
                value, _ = await mask_value(value, profile, fields=fields)
        if disclosure.active:
            await disclosure.recheck()
        return json.dumps(value, ensure_ascii=False, allow_nan=False) if serialized else value
    except Exception:
        raise DriverError("protected_content_unavailable") from None


async def invoke_mcp_action(connection_id, user_id, name, arguments):
    try:
        connection, user = await sync_to_async(_connection_and_user)(connection_id, user_id)
        action = await sync_to_async(_current_action)(connection, user, name)
        if action is None:
            raise MCPError("action_unavailable")
        safe_arguments = _validate_arguments(arguments, connection.project_id, action["group_ids"])
        from .group_grants import stored_effects
        context = await sync_to_async(_action_context)(
            user, connection.project_id, connection.pk, connection.group_ids,
            connection.object_grants if connection.object_grants is not None else {},
            stored_effects(connection.effects),
        )
        from .masking_contract import MODES, masking_contract
        if masking_contract() == MODES:
            disclosure = DisclosureSession(user, context, workload="mcp", route="mcp")
            disclosure.mode()
        else:
            disclosure = DisclosureSession(user, context)

        def current_authorization(_chat, _actor, tool_name):
            try:
                current_connection, current_user = _connection_and_user(connection_id, user_id)
                current_action = _current_action(current_connection, current_user, tool_name)
                if tool_name != name or current_action is None:
                    return False
                _validate_arguments(safe_arguments, current_connection.project_id,
                                    current_action["group_ids"])
                return True
            except MCPError:
                return False

        content, sources = await invoke_tool(
            action["tool"], user, context, safe_arguments, "cloud",
            disclosure=disclosure, authorization_check=current_authorization, native_content=True,
            defer_protected=getattr(disclosure, "_mode", None) == "context",
        )
        if not isinstance(sources, list):
            raise DriverError("execution_output_invalid")
        content = await _mask_egress(content, disclosure, action["tool"], "content")
        sources = await _mask_egress(sources, disclosure, action["tool"], "sources")
        if contains_protected([content, sources]):
            raise DriverError("protected_content_unavailable")
        if disclosure.active:
            await disclosure.recheck()
        try:
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False, allow_nan=False)
            if getattr(disclosure, "_mode", None) is not None:
                from .limits import get_limit
                if len(content.encode("utf-8")) > get_limit("max_prompt_bytes"):
                    raise ValueError
            source_bytes = json.dumps(sources, ensure_ascii=False, allow_nan=False,
                                      separators=(",", ":")).encode("utf-8")
        except Exception:
            raise DriverError("protected_content_unavailable") from None
        if len(source_bytes) > MAX_TOOL_CITATION_BYTES:
            raise DriverError("execution_output_invalid")
        current_connection, current_user = await sync_to_async(_connection_and_user)(connection_id, user_id)
        current_action = await sync_to_async(_current_action)(current_connection, current_user, name)
        if current_action is None:
            raise DriverError("access_lost")
        _validate_arguments(safe_arguments, current_connection.project_id, current_action["group_ids"])
        if disclosure.active:
            await disclosure.recheck()
        return content, sources
    except MCPError:
        raise DriverError("access_lost") from None
    except DriverError:
        raise
    except Exception:
        raise DriverError("provider_error") from None
