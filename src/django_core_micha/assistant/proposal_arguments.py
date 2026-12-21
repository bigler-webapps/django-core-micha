"""Arguments of a `propose` tool must never carry masking placeholders into stored data."""
import re

PLACEHOLDER_REFUSED = "proposal_placeholder_refused"

# Formats written by masking.py and masking_selected.py: `[NAME_<hex>]` and `[MASKED]`.
_PLACEHOLDER = re.compile(r"\[NAME_[0-9a-fA-F]+\]|\[MASKED\]")


def contains_placeholder(value):
    """Check every string value and dict key at any depth (iterative, so depth cannot exhaust the stack)."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            if _PLACEHOLDER.search(item):
                return True
        elif isinstance(item, dict):
            stack.extend(item.keys())
            stack.extend(item.values())
        elif isinstance(item, (list, tuple, set, frozenset)):
            stack.extend(item)
    return False
