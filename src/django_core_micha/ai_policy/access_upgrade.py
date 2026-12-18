"""Decide whether a received Access contract v2 replaces a stored v1 state in place.

The central service serves one revision as v1 content (with an operator route) or
as v2 content (operator grants, no route) depending on the contract versions the
consumer advertises. Only that contract change may differ between the stored and
the received state; everything else at an equal revision stays a conflict.
"""

GROUP_NAMES = ("user", "privileged", "operator")
SAME_AT_EQUAL_REVISION = ("app_id", "environment", "revision", "standard", "default_family")
DERIVED_TOP_LEVEL = ("allowed", "families", "verified_execution")


def is_contract_upgrade_pair(stored_access, received_access):
    """True when a stored v1 access meets a received v2 access."""
    return (stored_access is not None and received_access is not None
            and stored_access["contract_version"] == 1 and received_access["contract_version"] == 2)


def _route_pair(route, families):
    """Return the (source_id, model_id) of a stored route, or None when it is not resolvable."""
    if "model_id" in route:
        return route["source_id"], route["model_id"]
    rows = [row for row in families if row["source_id"] == route["source_id"]
            and row["provider"] == route["provider"] and row["family"] == route["family"]]
    return (rows[0]["source_id"], rows[0]["model_id"]) if len(rows) == 1 else None


def _without_pair(container, pair):
    """allowed, families (rows and their legacy lists) and proofs of a group or top level, minus the route pair."""
    allowed = {source: [model for model in models if (source, model) != pair]
               for source, models in container["allowed"].items()}
    families = [{**row, "legacy": [item for item in row["legacy"] if (item["source_id"], item["model_id"]) != pair]}
                if "legacy" in row else row
                for row in container["families"] if (row["source_id"], row["model_id"]) != pair]
    return {"allowed": {source: models for source, models in allowed.items() if models}, "families": families,
            "verified_execution": [proof for proof in container["verified_execution"]
                                   if (proof["source_id"], proof["model_id"]) != pair]}


def _comparable_group(group, name, pair):
    """The group without what the contract change causes (route pair, operator grants)."""
    result = {key: value for key, value in group.items() if not (name == "operator" and key == "claude_subscription")}
    if pair is not None:
        result.update(_without_pair(group, pair))
        # The route source keeps its mode; only its route is rewritten by the contract change.
        result["masking"] = {source: ({key: value for key, value in entry.items() if key != "route"}
                                      if source == pair[0] else entry)
                             for source, entry in group["masking"].items()}
    return result


def _comparable_top_level(state, pair):
    """The top-level fields BCO derives from the groups, without the route pair."""
    if pair is None:
        return {key: state[key] for key in DERIVED_TOP_LEVEL}
    return _without_pair(state, pair)


def _lists_pair(container, pair):
    """True when allowed or families of a group or top level still contain the route pair."""
    return (pair[1] in container["allowed"].get(pair[0], ())
            or any((row["source_id"], row["model_id"]) == pair for row in container["families"]))


def _pair_stripped_one_sidedly(old, new, pair):
    """Stripping the pair on both sides is only sound if v1 granted it everywhere and v2 grants it nowhere."""
    return (all(pair[1] in old["access"][name]["allowed"].get(pair[0], ()) for name in GROUP_NAMES)
            and not any(_lists_pair(new["access"][name], pair) for name in GROUP_NAMES)
            and not _lists_pair(new, pair))


def upgrade_allowed(old, checked):
    """Decide the in-place upgrade of stored v1 state `old` (policy dict shape) to validated v2 `checked`."""
    new = checked.as_dict()
    if any(old[key] != new[key] for key in SAME_AT_EQUAL_REVISION):
        return False
    stored_route = old["operator_route"]
    route = stored_route["route"] if stored_route else None
    pair = None
    if route is not None:
        pair = _route_pair(route, old["families"])
        grant = new["access"]["operator"]["claude_subscription"]
        chat = grant["chat"] if isinstance(grant, dict) else None
        if pair is None or not isinstance(chat, dict) or (chat["source_id"], chat["model_id"]) != pair:
            return False
        if not _pair_stripped_one_sidedly(old, new, pair):
            return False
    return (_comparable_top_level(old, pair) == _comparable_top_level(new, pair)
            and all(_comparable_group(old["access"][name], name, pair) == _comparable_group(new["access"][name], name, pair)
                    for name in GROUP_NAMES))
