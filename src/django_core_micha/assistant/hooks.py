import logging
import re
from dataclasses import dataclass
import inspect
from django.db import transaction
from django.conf import settings
from django.utils.module_loading import import_string

log = logging.getLogger(__name__)

EFFECT_READ = "read"
EFFECT_PROPOSE = "propose"
EFFECTS = (EFFECT_READ, EFFECT_PROPOSE)


@dataclass(frozen=True)
class ToolSpec:
    """A registered tool. `effect` is mandatory: `read` returns data, `propose` only creates a proposal."""
    name: str
    label: str
    description: str
    input_schema: dict
    handler: object
    protected: bool = False
    static_text: tuple = ()
    masking: tuple = ()
    effect: str | None = None

@dataclass(frozen=True)
class ToolResult:
    """Tool output with an opaque, app-owned authorization reference."""
    content: object
    sources: list
    validity_reference: str


@dataclass(frozen=True)
class AfterTurnResult:
    text: str | None = None
    frames: list = ()
    repair: str | None = None

def _hook(name, default=None):
    value=getattr(settings, "DCM_ASSISTANT_"+name, default)
    return import_string(value) if isinstance(value,str) else value
def build_system_prompt(chat):
    fn=_hook("SYSTEM_PROMPT_BUILDER")
    return fn(chat) if fn else "You are a helpful assistant. Use registered read-only tools when useful."
def tool_registry():
    return _validate_tool_registry(_hook("TOOL_REGISTRY", []))

def _validate_tool_registry(value):
    if value is None:
        value = []
    # A hook that returns a scalar (False, 0, a string, a mapping) is a bug, not "no tools": fail the turn.
    if isinstance(value, (str, bytes, dict)) or not hasattr(value, "__iter__"):
        raise ValueError("invalid_tool_registry")
    try:
        tools = list(value)
        names = [tool.name for tool in tools]
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("invalid_tool_registry") from exc
    if any(not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) for name in names):
        raise ValueError("invalid_tool_registry")
    if len(names) != len(set(names)):
        raise ValueError("invalid_tool_registry")
    if any(not isinstance(getattr(tool, "input_schema", None), dict) for tool in tools):
        raise ValueError("invalid_tool_registry")
    if any(not isinstance(getattr(tool, "effect", None), str) or tool.effect not in EFFECTS for tool in tools):
        raise ValueError("invalid_tool_registry")
    from .disclosure import FieldSelection
    from .masking_selected import rules_overlap
    from .masking_modes import validate_exclusions
    for tool in tools:
        selections = getattr(tool, "masking", ())
        if (not isinstance(selections, (tuple, list)) or any(
                not isinstance(selection, FieldSelection) or not isinstance(selection.category, str) or
                any(not isinstance(rules, dict) or any(
                    not isinstance(path, tuple) or not isinstance(kind, str)
                    for path, kind in rules.items()) for rules in (selection.content, selection.sources))
                for selection in selections)):
            raise ValueError("invalid_tool_registry")
        if any(rules_overlap(getattr(a, surface), getattr(b, surface))
               for i, a in enumerate(selections) for b in selections[i + 1:]
               for surface in ("content", "sources")):
            raise ValueError("invalid_tool_registry")
        try:
            for selection in selections:
                for surface in ("content", "sources"):
                    exclusions = validate_exclusions(getattr(selection, "exclude_" + surface))
                    if any(rules_overlap({path: None}, getattr(selection, surface)) for path in exclusions):
                        raise ValueError
        except Exception:
            raise ValueError("invalid_tool_registry") from None
        paths = getattr(tool, "static_text", ())
        if (not isinstance(paths, (tuple, list)) or any(
                not isinstance(path, tuple) or not path or
                any(not isinstance(part, str) or not part for part in path)
                for path in paths)):
            raise ValueError("invalid_tool_registry")
    return tools

def registered_tools(chat):
    """Every validated tool the app registers for this chat or MCP context, before any grant applies."""
    hook = _hook("TOOLS_FOR_CHAT")
    tools = hook(chat) if hook else None
    if tools is None:
        return tool_registry() if hook is None or not chat.scope else []
    return _validate_tool_registry(tools)


def tools_for_chat(chat):
    tools = registered_tools(chat)
    allowed = None
    if _hook("GROUP_CATALOGUE") is not None:
        from .group_grants import allowed_tools
        allowed = allowed_tools(chat, chat.owner)
    if allowed is None:
        # Without a private grant nothing can hold the `propose` effect.
        return [tool for tool in tools if tool.effect == EFFECT_READ]
    return [tool for tool in tools if tool.name in allowed]

def validate_client_context(chat, user, context):
    fn = _hook("CLIENT_CONTEXT")
    return fn(chat, user, context) if fn else context

def can_access_scope(user, scope):
    fn=_hook("SCOPE_PERMISSION")
    return bool(fn(user, scope)) if fn else not scope

@transaction.atomic
def build_turn_context(chat, user, message, turn, client_context=None):
    fn = _hook("TURN_CONTEXT")
    if not fn: return None
    from .group_grants import allowed_objects, allowed_selectors, authorized_chat
    if _hook("GROUP_CATALOGUE") is not None:
        # The live chat decides, never the caller's copy of its scope.
        chat = authorized_chat(getattr(chat, "pk", None), user)
        user = chat._authorized_actor
    selectors = allowed_selectors(chat, user)
    objects = allowed_objects(chat, user)
    try:
        params = inspect.signature(fn).parameters.values()
        names = {p.name for p in params}
        variadic = any(p.kind == p.VAR_KEYWORD for p in params)
    except (TypeError, ValueError):
        names, variadic = set(), False
    # Legacy hooks cannot demonstrate that their data respects a private chat grant.
    if selectors is not None and "allowed_selectors" not in names:
        return None
    if objects and "allowed_objects" not in names and not variadic:
        return None
    kwargs = {}
    if objects:
        kwargs["allowed_objects"] = objects
    if "client_context" in names or variadic:
        kwargs["client_context"] = client_context
    if selectors is not None:
        kwargs["allowed_selectors"] = frozenset(selectors)
    return fn(chat, user, message, turn, **kwargs)

def subscription_allowed(user, chat):
    """The app's narrowing of the subscription route for one chat; without the hook nothing is narrowed.

    Only ``True`` allows: a hook that raises or returns anything else refuses, which is not an error for the caller.
    A stored chat is read fresh, so the answer follows its current state.
    """
    try:
        hook = _hook("SUBSCRIPTION_ALLOWED")
        if hook is None:
            return True
        if not chat._state.adding:
            chat = type(chat)._default_manager.get(pk=chat.pk)
        with transaction.atomic():  # a database error inside the hook must not break the caller's transaction
            allowed = hook(user, chat)
    except Exception as exc:
        log.error("Assistant subscription hook failed (%s)", type(exc).__name__)
        return False
    if type(allowed) is not bool:
        log.error("Assistant subscription hook returned no bool")
        return False
    return allowed

def process_after_turn(chat, user, turn, text):
    fn = _hook("AFTER_TURN")
    return fn(chat, user, turn, text) if fn else None

def turn_is_valid(chat, user, turn):
    fn = _hook("TURN_VALIDITY")
    return bool(fn(chat, user, turn)) if fn else True

def prompt_version():
    # Unlike callable hooks, this setting is a literal version tag; a string is not a dotted path.
    value = getattr(settings, "DCM_ASSISTANT_PROMPT_VERSION", None)
    return "" if value is None else str(value)


def protected_input_spec(chat, user, turn):
    from .disclosure import ProtectedInputSpec
    from .drivers.base import DriverError
    try:
        fn = _hook("PROTECTED_INPUT")
        value = fn(chat, user, turn) if fn is not None else None
        if value is not None and (type(value) is not ProtectedInputSpec
                or value.category not in settings.DCM_ASSISTANT_PROTECTED_CATEGORIES
                or (value.message_kind is not None and not isinstance(value.message_kind, str))):
            raise ValueError
        if value is not None:
            from .masking_modes import validate_exclusions
            if type(value.exclude_message) is not bool or (value.exclude_message and value.message_kind is not None):
                raise ValueError
            validate_exclusions(value.exclude_context)
        return value
    except Exception:
        raise DriverError("protected_content_unavailable") from None
