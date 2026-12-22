"""The purchasable entries of the app's configuration state and the features the app declares."""
from django.apps import apps
from django.conf import settings
from django.utils.functional import Promise

KINDS = ("personal_monthly", "team_monthly", "token_package", "trial")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _valid(row):
    return (isinstance(row, dict) and _text(row.get("id")) and row.get("kind") in KINDS
            and isinstance(row.get("prices"), dict)
            and (row.get("kind") != "team_monthly"
                 or type(row.get("max_members")) is int and row["max_members"] >= 1))


def entries():
    """The validated catalogue entries of the kinds this package sells or grants."""
    if not apps.is_installed("django_core_micha.ai_policy"):
        return []
    from django_core_micha.ai_policy import app_config
    return [row for row in app_config.catalogue() if _valid(row)]


def entry(product_id):
    return next((row for row in entries() if row["id"] == product_id), None)


def declared_features():
    """``DCM_BILLING_FEATURES`` as ``[{key, label}]``; invalid and repeated items are skipped."""
    declared = getattr(settings, "DCM_BILLING_FEATURES", None)
    if not isinstance(declared, (list, tuple)):
        return []
    result, seen = [], set()
    for item in declared:
        if not isinstance(item, dict):
            continue
        key, label = item.get("key"), item.get("label")
        if not _text(key) or key in seen or not (_text(label) or isinstance(label, Promise)):
            continue
        seen.add(key)
        result.append({"key": key, "label": str(label)})
    return result


def features_setting_problem():
    """Why a set ``DCM_BILLING_FEATURES`` is unusable, or ``""``; an unset setting is fine (nothing declared)."""
    declared = getattr(settings, "DCM_BILLING_FEATURES", None)
    if declared is None:
        return ""
    if not isinstance(declared, (list, tuple)):
        return "DCM_BILLING_FEATURES must be a list of {key, label} items."
    valid = declared_features()
    if len(valid) != len(declared):
        return "DCM_BILLING_FEATURES holds an item without a key and a label, or a repeated key."
    return ""


def features_of(row):
    """The entry's feature keys the app still declares, in declared order."""
    wanted = row.get("features") if row else None
    if not isinstance(wanted, (list, tuple)):
        return []
    return [item["key"] for item in declared_features() if item["key"] in wanted]
