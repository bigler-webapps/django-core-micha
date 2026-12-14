"""Public group choices and their private dispatch binding."""
from django.conf import settings

from django_core_micha.ai_policy.policy import current_policy, policy_enabled, refresh_policy
from django_core_micha.ai_policy.resolver import (ResolvedWorkload, credential_setting,
    source_config, source_label)
from .catalogue import entries, entry_enabled, entry_usable
from .hooks import _hook


def _usable(user, row):
    if row["driver"] != "claude_cli":
        return entry_usable(user, row)
    try:
        hook = _hook("ENTRY_ALLOWED")
        return entry_enabled(row) and (not hook or bool(hook(user, row)))
    except Exception:
        return False


def group_entries(user, *, project, chat=None, refresh=True):
    from django_core_micha.ai_policy.group_selection import group_entries as candidates
    return [row for row in candidates(user, project=project, chat=chat, rows=entries(),
                                      refresh=refresh) if _usable(user, row)]


def verify_group_selection(user, *, project, entry, revision, effort=None, chat=None):
    from django_core_micha.ai_policy.group_selection import resolve_group_selection
    if getattr(settings, "DCM_AI_POLICY_GROUP_ONLY", False) is True and not policy_enabled():
        raise ValueError("invalid_selection")
    row = resolve_group_selection(user, project=project, entry=entry, revision=revision,
                                  effort=effort, chat=chat, rows=entries())
    if not _usable(user, row):
        raise ValueError("invalid_selection")
    return row


def active():
    if getattr(settings, "DCM_AI_POLICY_GROUP_ONLY", False) is True:
        return True
    if policy_enabled():
        try:
            refresh_policy()
        except Exception:
            pass
    state = current_policy() if policy_enabled() else None
    return bool(state and state.access is not None)


def public(row):
    return {"id": row["entry_id"], "policy_revision": row["policy_revision"],
            "provider": row["provider"], "family": row["family"],
            "label": row["family_label"], "route_label": row["route_label"],
            "efforts": list(row["efforts"])}


def parse(value):
    if not isinstance(value, dict) or set(value) - {"entry", "policy_revision", "effort"}:
        raise ValueError("invalid_selection")
    if not isinstance(value.get("entry"), str) or type(value.get("policy_revision")) is not int:
        raise ValueError("invalid_selection")
    if "effort" in value and not isinstance(value["effort"], str):
        raise ValueError("invalid_selection")
    return value["entry"], value["policy_revision"], value.get("effort")


def choose(user, project, value, chat=None):
    entry, revision, effort = parse(value)
    row = verify_group_selection(user, project=project, entry=entry, revision=revision,
                                 effort=effort, chat=chat)
    return row, effort or row["efforts"][0]


def bind(chat, row, effort):
    chat.selected_entry_id, chat.selected_policy_revision = row["entry_id"], row["policy_revision"]
    chat.selected_provider, chat.selected_family = row["provider"], row["family"]
    chat.selected_driver, chat.selected_model = row["driver"], row["model"]
    chat.selected_source_id, chat.selected_effort = row["source_id"], effort


def resolve(user, chat, entry, revision, effort):
    row = verify_group_selection(user, project=chat.scope, entry=entry, revision=revision,
                                 effort=effort, chat=chat)
    config = source_config(row["source_id"]) or {}
    setting = credential_setting(config)
    credential = getattr(settings, setting, "") if isinstance(setting, str) else ""
    if config.get("driver") != row["driver"] or (row["driver"] != "claude_cli" and not credential):
        raise ValueError("invalid_selection")
    return ResolvedWorkload(row=row, source_id=row["source_id"], source_label=source_label(row),
        driver=row["driver"], model=row["model"], effort=effort, credential=credential,
        billing_source=str(config.get("billing_source") or "managed"), revision=revision,
        standard=bool(row.get("is_default")), provider=row["provider"], family=row["family"],
        capabilities=tuple(row.get("capabilities", ())))
