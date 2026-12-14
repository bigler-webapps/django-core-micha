"""Validate Access contracts; v2 adds independent Operator subscription grants.

Each v2 workload is false or names a CLI source, default model and masking mode;
chat additionally names the exact permitted model IDs. These are policy grants,
not evidence of local readiness or of a user's eligibility.
"""

from django.conf import settings


def validate_access(value, legacy_allowed):
    from .policy import PolicyError, _validate_families

    def invalid():
        raise PolicyError("invalid_access_contract")

    groups = ("user", "privileged", "operator")
    if (not isinstance(value, dict) or set(value) != {"contract_version", *groups}
            or type(value["contract_version"]) is not int or value["contract_version"] not in (1, 2)):
        invalid()
    version = value["contract_version"]
    result = {"contract_version": version}
    route_sets = []
    configured = getattr(settings, "DCM_AI_POLICY_SOURCES",
                         getattr(settings, "DCM_AI_POLICY_SOURCE_CREDENTIALS", {})) or {}
    for name in groups:
        group = value[name]
        if (not isinstance(group, dict) or set(group) != {"allowed", "standard", "masking",
                "claude_subscription", "families", "verified_execution"}):
            invalid()
        subscription = group["claude_subscription"]
        if version == 1 or name != "operator":
            if subscription is not False:
                invalid()
        elif subscription is not False:
            if not isinstance(subscription, dict) or set(subscription) != {"chat", "completion"}:
                invalid()
            for workload, grant in subscription.items():
                if grant is False:
                    continue
                keys = {"source_id", "model_id", "mode"} | ({"allowed"} if workload == "chat" else set())
                if (not isinstance(grant, dict) or set(grant) != keys
                        or any(not isinstance(grant[k], str) or not grant[k].strip()
                               for k in ("source_id", "model_id"))
                        or grant["mode"] not in ("standard", "context")):
                    invalid()
                config = configured.get(grant["source_id"]) if isinstance(configured, dict) else None
                if (not isinstance(config, dict) or config.get("driver") != "claude_cli"
                        or config.get("enabled", True) is False or config.get("eligible", True) is False):
                    invalid()
                if workload == "chat":
                    models = grant["allowed"]
                    if (not isinstance(models, list) or not models
                            or any(not isinstance(m, str) or not m.strip() for m in models)
                            or len(set(models)) != len(models) or grant["model_id"] not in models):
                        invalid()
        allowed, standard, masking = group["allowed"], group["standard"], group["masking"]
        if not isinstance(allowed, dict) or not allowed:
            invalid()
        for source, models in allowed.items():
            if (not isinstance(source, str) or not source.strip() or not isinstance(models, list)
                    or not models or any(not isinstance(m, str) or not m.strip() for m in models)
                    or len(set(models)) != len(models)):
                invalid()
        if (not isinstance(standard, dict) or set(standard) != {"source_id", "model_id"}
                or not isinstance(standard["source_id"], str) or not isinstance(standard["model_id"], str)
                or standard["model_id"] not in allowed.get(standard["source_id"], ())):
            invalid()
        raw_families = group["families"]
        if not isinstance(raw_families, list):
            invalid()
        default = next((row for row in raw_families if isinstance(row, dict)
                        and row.get("source_id") == standard["source_id"]
                        and row.get("model_id") == standard["model_id"]), None)
        if default is None or not isinstance(default.get("capabilities"), list) or "chat" not in default["capabilities"]:
            invalid()
        families, _, _ = _validate_families({"families": raw_families, "default_family": {
            "provider": default.get("provider"), "family": default.get("family")}}, allowed,
            allow_same_family=True)
        if {(row["source_id"], row["model_id"]) for row in families} != {
                (source, model) for source, models in allowed.items() for model in models}:
            invalid()
        if not isinstance(masking, dict) or not set(allowed).issubset(masking):
            invalid()
        for source, entry in masking.items():
            if (not isinstance(source, str) or not source.strip() or not isinstance(entry, dict)
                    or set(entry) != {"mode", "route"} or entry["mode"] not in ("standard", "context")
                    or not isinstance(entry["route"], str) or not entry["route"].strip()):
                invalid()
            config = configured.get(source) if isinstance(configured, dict) else None
            if source in allowed and (not isinstance(config, dict) or config.get("driver") != entry["route"]):
                invalid()
            if source in allowed and entry["mode"] == "context" and not any(
                    row["source_id"] == source and "chat" in row["capabilities"] for row in families):
                invalid()
        proofs = group["verified_execution"]
        if not isinstance(proofs, list):
            invalid()
        seen = set()
        for proof in proofs:
            if (not isinstance(proof, dict) or set(proof) != {"source_id", "model_id", "driver", "tool_version", "evidence"}
                    or any(not isinstance(v, str) or not v.strip() for v in proof.values())):
                invalid()
            key = tuple(proof[k] for k in ("source_id", "model_id", "driver", "tool_version"))
            config = configured.get(proof["source_id"], {}) if isinstance(configured, dict) else {}
            if (key in seen or not isinstance(config, dict) or config.get("driver") != proof["driver"]
                    or proof["model_id"] not in allowed.get(proof["source_id"], ())
                    or proof["tool_version"] != {"openai_api": "code_interpreter", "anthropic_api": "code_execution_20250825"}.get(proof["driver"])):
                invalid()
            seen.add(key)
        result[name] = {"allowed": {s: list(m) for s, m in allowed.items()}, "standard": dict(standard),
                        "masking": {s: dict(m) for s, m in masking.items()}, "claude_subscription": subscription,
                        "families": families, "verified_execution": [dict(p) for p in proofs]}
        route_sets.append({(source, model) for source, models in allowed.items() for model in models})
    if set.intersection(*route_sets) != {(s, m) for s, models in legacy_allowed.items() for m in models}:
        invalid()
    return result
