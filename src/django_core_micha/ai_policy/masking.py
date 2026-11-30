"""Validation and durable application of the independent masking publication."""
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction

from .policy import PolicyError, policy_enabled

BASE = {"birth_date", "iban", "bank_account_number", "card_number"}
CONTEXT = {"person_name", "address", "phone", "email"}
MAX_REVISION = (1 << 63) - 1


@dataclass(frozen=True)
class MaskingProfile:
    id: str
    revision: int
    version: int
    types: dict[str, bool]
    requires_detector: bool


def validate_masking(value, environment):
    if not isinstance(value, dict) or set(value) != {"schema", "revision", "environment", "profiles"}:
        raise PolicyError("invalid_masking_policy")
    revision, profiles = value["revision"], value["profiles"]
    if (type(value["schema"]) is not int or value["schema"] != 1 or
        type(revision) is not int or not 1 <= revision <= MAX_REVISION or value["environment"] != environment or
        not isinstance(profiles, dict) or set(profiles) != {"baseline", "context"}):
        raise PolicyError("invalid_masking_policy")
    clean = {}
    for name, types, includes, detectors in (("baseline", BASE, [], ["deterministic"]),
            ("context", CONTEXT, ["baseline"], ["deterministic", "local_context"])):
        item = profiles[name]
        if not isinstance(item, dict) or set(item) != {"id", "version", "includes", "detectors", "types", "name_restoration"}:
            raise PolicyError("invalid_masking_policy")
        if (item["id"] != name or type(item["version"]) is not int or not 1 <= item["version"] <= MAX_REVISION or
            not isinstance(item["includes"], list) or len(item["includes"]) != len(includes) or set(item["includes"]) != set(includes) or
            not isinstance(item["detectors"], list) or len(item["detectors"]) != len(detectors) or set(item["detectors"]) != set(detectors) or
            not isinstance(item["types"], dict) or set(item["types"]) != types or
            item["name_restoration"] not in ({"none", "authorised_names"} if name == "context" else {"none"})):
            raise PolicyError("invalid_masking_policy")
        rules = {}
        for kind, rule in item["types"].items():
            if (not isinstance(rule, dict) or set(rule) != {"action", "restorable"} or rule["action"] != "mask" or
                type(rule["restorable"]) is not bool or
                (rule["restorable"] and (kind != "person_name" or item["name_restoration"] != "authorised_names"))):
                raise PolicyError("invalid_masking_policy")
            rules[kind] = {"action": "mask", "restorable": rule["restorable"]}
        clean[name] = {"id": name, "version": item["version"], "includes": includes,
                       "detectors": detectors, "types": rules, "name_restoration": item["name_restoration"]}
    return revision, clean


def apply_masking(value):
    from .models import AIMaskingPolicy
    app = getattr(settings, "DCM_AI_POLICY_APP_ID", "")
    environment = getattr(settings, "DCM_AI_POLICY_ENVIRONMENT", "")
    if not app or not environment:
        raise PolicyError("policy_not_configured")
    revision, profiles = validate_masking(value, environment)
    with transaction.atomic():
        state, created = AIMaskingPolicy.objects.select_for_update().get_or_create(pk=1, defaults={
            "app_id": app, "environment": environment, "revision": revision, "profiles": profiles})
        if not created:
            if (state.app_id, state.environment) != (app, environment):
                raise PolicyError("policy_target_mismatch")
            if revision < state.revision:
                return False
            if revision == state.revision:
                if state.profiles != profiles:
                    raise PolicyError("conflicting_revision")
                return False
            state.revision, state.profiles = revision, profiles
            state.save(update_fields=("revision", "profiles"))
    return True


def get_masking_profile(profile_id):
    from .models import AIMaskingPolicy
    if not policy_enabled() or profile_id not in ("baseline", "context"):
        return None
    app = getattr(settings, "DCM_AI_POLICY_APP_ID", "")
    environment = getattr(settings, "DCM_AI_POLICY_ENVIRONMENT", "")
    if not app or not environment:
        return None
    state = AIMaskingPolicy.objects.filter(pk=1, app_id=app, environment=environment).first()
    if state is None:
        return None
    try:
        _, profiles = validate_masking({"schema": 1, "revision": state.revision,
            "environment": environment, "profiles": state.profiles}, environment)
        item = profiles[profile_id]
        rules = dict(profiles["baseline"]["types"])
        if profile_id == "context":
            rules.update(item["types"])
        return MaskingProfile(profile_id, state.revision, item["version"],
                              {k: v["restorable"] for k, v in rules.items()}, profile_id == "context")
    except (PolicyError, TypeError, KeyError):
        return None
