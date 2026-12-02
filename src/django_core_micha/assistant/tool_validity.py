"""Fail-closed checks for references attached to plain tool results."""
import inspect

from asgiref.sync import sync_to_async

NOTICE = "This material is no longer released."


async def valid_references(chat, user, references):
    if not references:
        return []
    try:
        from .hooks import _hook
        hook = _hook("TOOL_RESULT_VALIDITY")
        if hook is None:
            return [False] * len(references)
        result = await hook(chat, user, list(references)) if inspect.iscoroutinefunction(hook) else await sync_to_async(hook)(chat, user, list(references))
        if inspect.isawaitable(result):
            result = await result
        if not isinstance(result, (list, tuple)) or len(result) != len(references) or any(type(x) is not bool for x in result):
            return [False] * len(references)
        return list(result)
    except Exception:
        return [False] * len(references)


async def redact_results(chat, user, results):
    validity = await valid_references(chat, user, [ref for _, _, ref in results])
    for (row, key, _), valid in zip(results, validity):
        if not valid:
            row[key] = NOTICE
