"""Live per-chat group selection and catalogue intersection."""
import hashlib
import json
import re
from django.db import transaction
from .hooks import EFFECT_PROPOSE, EFFECT_READ, EFFECTS, _hook, registered_tools

_ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")


def normalize_effects(raw):
    """Validate a requested grant of effects: a non-empty, duplicate-free subset of the known effects."""
    if (not isinstance(raw, (list, tuple)) or not raw or len(raw) > len(EFFECTS)
            or any(not isinstance(item, str) or item not in EFFECTS for item in raw)
            or len(set(raw)) != len(raw)):
        raise ValueError("invalid_effects")
    return [effect for effect in EFFECTS if effect in raw]


def stored_effects(raw):
    """The effects a stored grant holds; anything unreadable holds `read` only, never more."""
    try:
        return frozenset(normalize_effects(raw))
    except ValueError:
        return frozenset({EFFECT_READ})


def chat_effects(chat):
    return stored_effects(getattr(chat, "effect_grants", None))


def offers_proposals(groups, tools):
    """True when an available member of the catalogue lists a registered `propose` tool."""
    proposing = {tool.name for tool in tools if tool.effect == EFFECT_PROPOSE}
    return any(name in proposing for group in groups for member in group["members"]
               if member["available"] for name in member["tools"])

def catalogue(chat, user):
    result = catalogue_with_scopes(chat, user)
    return None if result is None else result[0]

def catalogue_with_scopes(chat, user):
    provider = _hook("GROUP_CATALOGUE")
    return None if provider is None else validate_catalogue_with_scopes(provider(chat, user))

def validate_catalogue_with_scopes(raw):
    if isinstance(raw, list):
        groups, scopes = raw, []
    elif isinstance(raw, dict):
        groups, scopes = raw.get("groups"), raw.get("object_scopes", [])
    else:
        raise ValueError("invalid_group_catalogue")
    if not isinstance(scopes, list) or len(scopes) > 10:
        raise ValueError("invalid_group_catalogue")
    result, ids = [], set()
    for scope in scopes:
        if not isinstance(scope, dict):
            raise ValueError("invalid_group_catalogue")
        sid, objects = scope.get("id"), scope.get("objects")
        if (not isinstance(sid, str) or not _ID.fullmatch(sid) or sid in ids
                or not isinstance(scope.get("label"), str) or not isinstance(objects, list)
                or len(objects) > 500):
            raise ValueError("invalid_group_catalogue")
        ids.add(sid)
        projected, object_ids = [], set()
        for obj in objects:
            if not isinstance(obj, dict):
                raise ValueError("invalid_group_catalogue")
            oid = obj.get("id")
            if (not isinstance(oid, str) or not _ID.fullmatch(oid) or oid in object_ids
                    or not isinstance(obj.get("label"), str)):
                raise ValueError("invalid_group_catalogue")
            object_ids.add(oid)
            projected.append({"id": oid, "label": obj["label"]})
        result.append({"id": sid, "label": scope["label"], "objects": projected})
    validated = validate_catalogue(groups)
    for group in validated:
        if "object_scope" in group and group["object_scope"] not in ids:
            raise ValueError("invalid_group_catalogue")
    return validated, result

def validate_catalogue(groups):
    if not isinstance(groups, list) or len(groups) > 100:
        raise ValueError("invalid_group_catalogue")
    group_ids, member_ids = set(), set()
    result = []
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("invalid_group_catalogue")
        gid, members = group.get("id"), group.get("members")
        # Groups are functional areas only; the retired `kind` field is refused, not ignored.
        if (not isinstance(gid, str) or not _ID.fullmatch(gid) or gid in group_ids
                or "kind" in group or not isinstance(group.get("label"), str)
                or not isinstance(members, list) or len(members) > 100):
            raise ValueError("invalid_group_catalogue")
        group_ids.add(gid)
        projected = []
        for member in members:
            if not isinstance(member, dict):
                raise ValueError("invalid_group_catalogue")
            mid = member.get("id")
            available = member.get("available")
            tools, selectors = member.get("tools", []), member.get("selectors", [])
            if (not isinstance(mid, str) or not _ID.fullmatch(mid) or mid in member_ids
                    or not isinstance(member.get("label"), str) or type(available) is not bool
                    or "confirmation" in member
                    or any(not isinstance(items, list) or len(items) > 100 or
                           any(not isinstance(item, str) or not _ID.fullmatch(item) for item in items)
                           for items in (tools, selectors))
                    or (not available and not isinstance(member.get("unavailable_reason"), str))):
                raise ValueError("invalid_group_catalogue")
            member_ids.add(mid)
            projected.append({"id": mid, "label": member["label"], "available": available,
                              "unavailable_reason": member.get("unavailable_reason") if not available else None,
                              "tools": tools, "selectors": selectors})
        entry = {"id": gid, "label": group["label"], "members": projected}
        if "object_scope" in group:
            scope_id = group["object_scope"]
            if not isinstance(scope_id, str) or not _ID.fullmatch(scope_id):
                raise ValueError("invalid_group_catalogue")
            entry["object_scope"] = scope_id
        result.append(entry)
    return result


def catalogue_revision(groups, effects=None):
    """Digest of everything a grant depends on; `effects` maps tool names to their declared effect."""
    effects = effects or {}
    security = sorted((g["id"], sorted((m["id"], m["available"], sorted((t, effects.get(t, "")) for t in m["tools"]), sorted(m["selectors"])) for m in g["members"])) + ((g["object_scope"],) if "object_scope" in g else ()) for g in groups)
    return hashlib.sha256(json.dumps(security, separators=(",", ":")).encode()).hexdigest()


def tool_effects(tools):
    return {tool.name: tool.effect for tool in tools}


def enabled_ids(chat, groups):
    if chat.group_grants is None:
        # An unsaved chat has every group granted; the effects (default `read`) still limit what runs.
        return {g["id"] for g in groups}
    return set(chat.group_grants) if isinstance(chat.group_grants, list) else set()


def effective_ids(chat, groups):
    enabled = enabled_ids(chat, groups)
    return {m["id"] for g in groups if g["id"] in enabled for m in g["members"] if m["available"]}


def normalize_object_selection(raw, scopes):
    if not isinstance(raw, dict):
        raise ValueError("invalid_selection")
    known = {scope["id"]: {obj["id"] for obj in scope["objects"]} for scope in scopes}
    result = {}
    for key, value in raw.items():
        if key not in known:
            raise ValueError("invalid_selection")
        if value == "all":
            result[key] = "all"
        elif (isinstance(value, list) and all(isinstance(item, str) for item in value)
              and len(value) == len(set(value)) and set(value) <= known[key]):
            result[key] = list(value)
        else:
            raise ValueError("invalid_selection")
    return result

def effective_objects(stored, scopes):
    result = {}
    for scope in scopes:
        current = {obj["id"] for obj in scope["objects"]}
        value = stored.get(scope["id"]) if isinstance(stored, dict) else None
        if value == "all":
            result[scope["id"]] = frozenset(current)
        elif (isinstance(value, list) and all(isinstance(item, str) for item in value)
              and len(value) == len(set(value))):
            result[scope["id"]] = frozenset(current.intersection(value))
        else:
            result[scope["id"]] = frozenset()
    return result

def object_projection(stored, scopes):
    effective = effective_objects(stored, scopes)
    result = []
    for scope in scopes:
        value = stored.get(scope["id"]) if isinstance(stored, dict) else None
        selection = "all" if value == "all" else [obj["id"] for obj in scope["objects"] if obj["id"] in effective[scope["id"]]]
        result.append({**scope, "selection": selection})
    return result

def _chat_object_grants(chat, scopes):
    return chat.object_grants

def projection(chat, groups, scopes=()):
    enabled = enabled_ids(chat, groups)
    effective = effective_ids(chat, groups)
    tools = registered_tools(chat)
    result = {"supported": True, "grant_revision": str(chat.grant_revision),
            "catalogue_revision": catalogue_revision(groups, tool_effects(tools)),
            "effects": normalize_effects(sorted(chat_effects(chat))),
            "offers_proposals": offers_proposals(groups, tools),
            "groups": [{**g, "enabled": g["id"] in enabled,
                        "editable": any(m["available"] for m in g["members"]),
                        "members": [{**{k: v for k, v in m.items() if k not in {"tools", "selectors"}},
                                     "effective": m["id"] in effective} for m in g["members"]]} for g in groups]}
    if scopes:
        result["object_scopes"] = object_projection(_chat_object_grants(chat, scopes), scopes)
    return result


def save_selection(chat, groups, selected, effects=(EFFECT_READ,), object_selection=None, scopes=()):
    # Unknown IDs are dropped, so a later-added group is never pre-enabled by a stale or forged selection.
    known = {group["id"] for group in groups}
    granted_effects = normalize_effects(effects)
    if scopes:
        chat.object_grants = normalize_object_selection({} if object_selection is None else object_selection, scopes)
    chat.effect_grants = granted_effects
    chat.group_grants = [gid for gid in selected if gid in known]
    chat.grant_revision += 1
    fields = ["group_grants", "effect_grants", "grant_revision"]
    if scopes:
        fields.append("object_grants")
    chat.save(update_fields=fields)

def authorized_chat(chat_id, user):
    """Resolve the live chat and actor boundary before using catalogue state."""
    from django.core.exceptions import PermissionDenied, ValidationError
    from django.contrib.auth import get_user_model
    from .access import can_view_chat
    from .models import AssistantChat
    if chat_id is None or user is None or not getattr(user, "is_authenticated", False) or user.pk is None:
        raise PermissionDenied("access_lost")
    try:
        actor = get_user_model()._default_manager.filter(pk=user.pk).first()
        chat = AssistantChat.objects.filter(pk=chat_id).first()
    except (ValueError, TypeError, ValidationError):
        raise PermissionDenied("access_lost")
    if (actor is None or not actor.is_authenticated or not getattr(actor, "is_active", True)
            or chat is None or chat.archived_at or not can_view_chat(actor, chat)):
        raise PermissionDenied("access_lost")
    chat._authorized_actor = actor
    if chat.owner_id == actor.pk:
        chat.owner = actor
    return chat


def _live_grant(chat, user):
    """The live chat, its catalogue and the effective member ids; None when no private grant applies."""
    from .hooks import is_shared_scope
    if _hook("GROUP_CATALOGUE") is None:
        return None
    chat = authorized_chat(getattr(chat, "pk", None), user)
    if is_shared_scope(chat.scope):
        return None
    groups = catalogue(chat, chat._authorized_actor)
    return chat, groups, effective_ids(chat, groups)


def _allowed(chat, user, key):
    live = _live_grant(chat, user)
    if live is None:
        return None
    _, groups, effective = live
    return {item for group in groups for member in group["members"]
            if member["id"] in effective for item in member[key]}


def allowed_tools(chat, user):
    """Names of the tools whose group is granted and whose effect the chat's grant holds."""
    live = _live_grant(chat, user)
    if live is None:
        return None
    chat, groups, effective = live
    effects, declared = chat_effects(chat), tool_effects(registered_tools(chat))
    return {name for group in groups for member in group["members"]
            if member["id"] in effective for name in member["tools"]
            if declared.get(name) in effects}


def allowed_selectors(chat, user):
    return _allowed(chat, user, "selectors")


def tool_authorization(chat_id, user, name):
    from django.core.exceptions import PermissionDenied
    from .hooks import tools_for_chat
    try:
        chat = authorized_chat(chat_id, user)
        allowed = allowed_tools(chat, chat._authorized_actor)
        if allowed is None:
            # No private grant applies, so a tool that is not read-only is never allowed.
            return not any(tool.name == name and tool.effect != EFFECT_READ
                           for tool in registered_tools(chat)), None
        return name in allowed and any(tool.name == name for tool in tools_for_chat(chat)), None
    except PermissionDenied:
        return False, None


def allowed_objects(chat, user):
    from .hooks import is_shared_scope
    if _hook("GROUP_CATALOGUE") is None:
        return None
    chat = authorized_chat(getattr(chat, "pk", None), user)
    if is_shared_scope(chat.scope):
        return None
    groups, scopes = catalogue_with_scopes(chat, chat._authorized_actor)
    objects = effective_objects(_chat_object_grants(chat, scopes), scopes)
    effective = effective_ids(chat, groups)
    active = {g.get("object_scope") for g in groups if any(m["id"] in effective for m in g["members"])}
    return {key: value if key in active else frozenset() for key, value in objects.items()}

def tool_object_scopes(chat_id, user):
    chat = authorized_chat(chat_id, user)
    return allowed_objects(chat, chat._authorized_actor)
