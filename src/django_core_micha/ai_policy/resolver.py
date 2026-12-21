"""Private source/model resolution of the central release.

A provider account id (the state's ``providers`` entry of a family, the ``source_id`` of a row) maps to the
app's own credential setting through ``DCM_AI_POLICY_SOURCES``; the credentials themselves never leave the app.
"""

from dataclasses import dataclass, field
from importlib.util import find_spec
from shutil import which

from django.conf import settings

from . import app_config
from .policy import policy_enabled


@dataclass(frozen=True)
class ResolvedWorkload:
    row: dict
    source_id: str
    source_label: str
    driver: str
    model: str
    effort: str
    credential: str = field(repr=False)
    billing_source: str
    revision: int | None
    standard: bool
    provider: str = ""
    family: str = ""
    capabilities: tuple = ()


def configured_sources():
    value = getattr(settings, "DCM_AI_POLICY_SOURCES",
                    getattr(settings, "DCM_AI_POLICY_SOURCE_CREDENTIALS", {})) or {}
    return value if isinstance(value, dict) else {}


def source_id(row):
    return str(row.get("source_id") or f"{row.get('driver', '')}:{row.get('model', '')}")


def source_label(row):
    source = source_id(row)
    configured = source_config(source) or {}
    return str(row.get("source_label") or row.get("source_name") or configured.get("label") or source)


def source_config(source):
    value = configured_sources().get(source)
    if isinstance(value, str):
        return {"credential_setting": value}
    return value if isinstance(value, dict) else None


def credential_setting(config):
    return config.get("credential_setting") or config.get("setting")


def source_available(row):
    if not policy_enabled():
        return True
    config = source_config(source_id(row)) or {}
    driver = row.get("driver")
    if driver == "claude_cli" and row.get("grant_revision"):
        return bool(which("claude"))
    setting_name = credential_setting(config)
    if not setting_name or not getattr(settings, setting_name, ""):
        return False
    if driver == "claude_cli":
        return bool(which("claude"))
    library = {"openai_api": "openai", "anthropic_api": "anthropic"}.get(driver)
    return library is not None and find_spec(library) is not None


def source_eligible(user, row):
    source = source_id(row)
    config = source_config(source)
    if policy_enabled() and config is None:
        return False
    if config is not None and (config.get("enabled", True) is False or config.get("eligible", True) is False):
        return False
    if config is not None and config.get("driver") and config["driver"] != row.get("driver"):
        return False
    hook = getattr(settings, "DCM_AI_POLICY_SOURCE_ELIGIBLE", None)
    if isinstance(hook, str):
        from django.utils.module_loading import import_string
        hook = import_string(hook)
    if hook:
        try:
            if not hook(user, source):
                return False
        except Exception:
            return False
    return True


def local_rows(rows, user=None):
    """The app's own rows; in a managed deployment only those whose provider account is configured here."""
    rows = [dict(row) for row in rows]
    if not policy_enabled():
        return rows
    return [{**row, "source_id": source_id(row), "source_label": source_label(row)}
            for row in rows if source_eligible(user, row) and source_available(row)]


FAMILY_DRIVERS = {"openai": "openai_api", "claude": "anthropic_api"}


def _released_workload(*, model, effort, eligible, user):
    """The model of the stored configuration state: the same for every app and group.

    The model is chosen among the released ones (the state's ``default_model`` without a request); the
    provider account comes from the state's ``providers`` for the model's family, the credential from the
    app's own setting for that account. A request that is not released is refused before any provider call.
    """
    released, accounts = app_config.models(), app_config.providers()
    candidates = []
    for item in released:
        driver = FAMILY_DRIVERS.get(item["family"])
        account = accounts.get(item["family"])
        if driver is None or not account:
            continue
        row = {"id": item["id"], "driver": driver, "model": item["id"], "efforts": list(item["efforts"]),
               "default_effort": item["default_effort"], "source_id": account, "provider": item["family"]}
        if not source_eligible(user, row):
            continue
        if eligible is None or eligible(user, row):
            candidates.append(row)
    if model is not None:
        if not any(item["id"] == model for item in released):
            raise ValueError("invalid_selection")
        candidates = [row for row in candidates if row["id"] == model]
        if not candidates:
            raise ValueError("invalid_selection")
    elif not candidates:
        raise ValueError("unavailable")
    else:
        default = app_config.default_model()
        candidates.sort(key=lambda row: row["id"] != default)  # stable: the default first, then the state's order
    row = candidates[0]
    if effort is not None and effort not in row["efforts"]:
        raise ValueError("invalid_selection")
    config = source_config(row["source_id"])
    if config is None or (config.get("driver") and config["driver"] != row["driver"]):
        raise ValueError("invalid_selection" if model is not None else "unavailable")
    setting_name = credential_setting(config)
    credential = getattr(settings, setting_name, "") if isinstance(setting_name, str) else ""
    if not credential:
        raise ValueError("invalid_selection" if model is not None else "unavailable")
    return ResolvedWorkload(row=row, source_id=row["source_id"], source_label=source_label(row), driver=row["driver"],
        model=row["model"], effort=effort or row["default_effort"], credential=credential,
        billing_source=str(config.get("billing_source") or "managed"), revision=None, standard=False,
        provider=row["provider"])


def resolve_workload(user, *, rows=None, entry=None, source=None, driver=None, model=None,
                    effort=None, eligible=None):
    if rows is None:
        if entry is not None or source is not None or driver is not None:
            raise TypeError("entry, source and driver select among catalogue rows; pass rows or use model")
        return _released_workload(model=model, effort=effort, eligible=eligible, user=user)
    # Transitional path used only by the assistant (its own catalogue rows); the keyword goes away with the
    # assistant's move to the central release.
    candidates = local_rows(rows, user)
    if eligible is not None:
        candidates = [row for row in candidates if eligible(user, row)]
    explicit = entry is not None or source is not None or driver is not None or model is not None
    if entry is not None:
        candidates = [row for row in candidates if _entry_id(row) == entry]
    else:
        if source is not None:
            candidates = [row for row in candidates if source_id(row) == source]
        if driver is not None:
            candidates = [row for row in candidates if row.get("driver") == driver]
        if model is not None:
            candidates = [row for row in candidates if row.get("model") == model]
        if explicit and len(candidates) > 1:
            raise ValueError("invalid_selection")
    if not candidates:
        raise ValueError("invalid_selection" if explicit else "unavailable")
    row = candidates[0]
    selected_effort = effort if effort in (row.get("efforts") or []) else (row.get("efforts") or ["medium"])[0]
    if effort is not None and effort not in (row.get("efforts") or []):
        raise ValueError("invalid_selection")
    credential = ""
    billing = "deployment"
    if policy_enabled():
        config = source_config(source_id(row)) or {}
        if config.get("driver") and config["driver"] != row.get("driver"):
            raise ValueError("invalid_selection")
        setting_name = credential_setting(config)
        credential = getattr(settings, setting_name, "") if isinstance(setting_name, str) else ""
        if not credential:
            raise ValueError("unavailable" if not explicit else "invalid_selection")
        billing = str(config.get("billing_source") or "managed")
    return ResolvedWorkload(row=row, source_id=source_id(row), source_label=source_label(row),
        driver=row["driver"], model=row["model"], effort=selected_effort, credential=credential,
        billing_source=billing, revision=None, standard=False)


def _entry_id(row):
    if row.get("provider") and row.get("family"):
        return str(row.get("entry_id") or f"{row['provider']}:{row['family']}")
    identity = row.get("source_id") or row["driver"]
    return str(row.get("entry_id") or f"{identity}:{row['model']}")


def effective_entry_id(row):
    return _entry_id(row)


ResolvedSelection = ResolvedWorkload
resolve = resolve_workload
