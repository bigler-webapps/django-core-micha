"""Shared provider errors, effort mapping, tool execution and spend accounting."""
import asyncio
import inspect
import json
import logging
import re
from dataclasses import dataclass

from asgiref.sync import sync_to_async

log = logging.getLogger(__name__)
_API_KEY_RE = re.compile(r"sk-[A-Za-z0-9_-]{8,}")
DEFAULT_MAX_OUTPUT_TOKENS = 8192


def log_provider_error(driver, model, exc):
    """Log provider error details without allowing logging failures to mask the error."""
    try:
        body = getattr(exc, "body", None)
        fields = body if isinstance(body, dict) else {}
        nested = fields.get("error")
        if isinstance(nested, dict):
            fields = {**fields, **nested}
        message = fields.get("message") or (body if isinstance(body, str) else None) or getattr(exc, "message", None) or str(exc)
        error_type = fields.get("type") or getattr(exc, "type", None) or type(exc).__name__
        status = getattr(exc, "status_code", None)
        code = fields.get("code") or getattr(exc, "code", None)
        param = fields.get("param") or getattr(exc, "param", None)

        def clean(value):
            if value is None:
                return None
            return _API_KEY_RE.sub("[REDACTED]", str(value))[:1000]  # bounded: a provider message may quote request parts

        log.warning(
            "Provider call failed driver=%s model=%s status=%s type=%s code=%s param=%s message=%s",
            clean(driver), clean(model), clean(status), clean(error_type), clean(code), clean(param), clean(message),
        )
    except Exception:
        # Diagnostics must never replace the provider exception being handled.
        return


class DriverError(Exception):
    def __init__(self, code="provider_error", message=None):
        self.code = code
        self.before_init = False
        super().__init__(message or code)


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


def map_effort(driver, effort):
    if effort not in {"low", "medium", "high", "max"}:
        raise DriverError("invalid_selection")
    if driver == "claude_cli": return {"low":"low","medium":"medium","high":"high","max":"high"}[effort]
    if driver == "openai_api": return {"low":"low","medium":"medium","high":"high","max":"xhigh"}[effort]
    if driver == "anthropic_api": return {"low":"low","medium":"medium","high":"high","max":"high"}[effort]
    return effort


def estimate_tokens(prompt_bytes, output_tokens=2048):
    """The token estimate a reservation prices (also what an aborted call is charged)."""
    return max(1, (prompt_bytes + 1) // 2), int(output_tokens)


def _reserve(user_id, model, prompt_bytes, output_tokens=2048):
    from django_core_micha.extraction.cost_guard import AICostLimitExceeded, estimate_cost_cents, reserve_user_budget
    input_tokens, output_tokens = estimate_tokens(prompt_bytes, output_tokens)
    try:
        return reserve_user_budget(user_id=user_id,
            cents=estimate_cost_cents(model=model, input_tokens=input_tokens, output_tokens=output_tokens))
    except AICostLimitExceeded as exc:
        raise DriverError("quota_exceeded") from exc


def release_unstarted(reservation):
    """Release a reservation for a provider call that was never started."""
    from django_core_micha.extraction.cost_guard import release_reservation
    release_reservation(reservation=reservation)


def _definitively_unbilled(exc):
    status = getattr(exc, "status_code", None)
    return isinstance(status, int) and 400 <= status < 500 and status not in {408, 409, 429}


async def charge_aborted(reservation, *, user, provider, model, input_tokens_estimate,
                         output_tokens_estimate, reference, exc, source_id="", purpose="chat_aborted"):
    """Settle the local budget reservation and mark unreported provider usage unresolved."""
    from django_core_micha.extraction.cost_guard import settle_reservation
    try:
        settle_reservation(reservation=reservation, response=type("R", (), {"usage": Usage(
            int(input_tokens_estimate), int(output_tokens_estimate))})(), model=model)
    except Exception as settle_exc:
        # The provider failure being handled must stay the one that escapes.
        log.warning("Could not settle aborted AI call (%s)", type(settle_exc).__name__)
    try:
        from django.apps import apps
        if not apps.is_installed("django_core_micha.billing"):
            return
        from django_core_micha.billing.services import record_ai_call
        from asgiref.sync import sync_to_async
        await asyncio.shield(sync_to_async(record_ai_call, thread_sensitive=True)(
            user=user, provider=provider, model=model,
            input_tokens=0, output_tokens=0, source_id=source_id,
            usage_reported=False, purpose=purpose, reference=reference,
        ))
    except BaseException as record_exc:
        # Keep the provider exception (including cancellation) as the one that escapes.
        log.warning("Could not record aborted AI call (%s)", type(record_exc).__name__)


def _settle(reservation, model, usage):
    from django_core_micha.extraction.cost_guard import settle_reservation
    settle_reservation(reservation=reservation, response=type("R", (), {"usage": Usage(
        int(getattr(usage, "input_tokens", 0) or 0), int(getattr(usage, "output_tokens", 0) or 0))})(), model=model)


async def call_with_budget(*, user_id, model, prompt_bytes, operation):
    """Reserve before every SDK call; settle only on a final response, release on failure."""
    from django_core_micha.extraction.cost_guard import release_reservation
    reservation = _reserve(user_id, model, prompt_bytes)
    try:
        response = await operation()
        usage = getattr(response, "usage", None)
        if usage is None and hasattr(response, "get_final_message"):
            response = await response.get_final_message()
            usage = getattr(response, "usage", None)
        _settle(reservation, model, usage)
        return response
    except BaseException:
        release_reservation(reservation=reservation)
        raise


async def invoke_tool(tool, user, chat, arguments, trust_class, *, disclosure=None,
                      authorization_check=None, native_content=False, validity_references=None,
                      defer_protected=False):
    if not isinstance(arguments, dict):
        raise DriverError("invalid_output")
    try:
        handler = tool.handler
        from ..hooks import _hook
        if authorization_check is not None:
            if inspect.iscoroutinefunction(authorization_check):
                allowed = await authorization_check(chat, user, tool.name)
            else:
                allowed = await sync_to_async(authorization_check)(chat, user, tool.name)
            if allowed is not True:
                raise DriverError("access_lost")
        elif _hook("GROUP_CATALOGUE") is not None:
            from ..group_grants import tool_authorization, tool_object_scopes
            allowed, _ = await sync_to_async(tool_authorization)(getattr(chat, "pk", None), user, tool.name)
            if not allowed:
                raise DriverError("access_lost")
            objects = await sync_to_async(tool_object_scopes)(getattr(chat, "pk", None), user)
            if objects:
                chat.allowed_objects = objects
            elif hasattr(chat, "allowed_objects"):
                del chat.allowed_objects
        elif getattr(tool, "effect", None) == "propose":
            # No grant exists here, so nothing can hold the `propose` effect.
            raise DriverError("access_lost")
        if getattr(tool, "effect", None) == "propose":
            from ..proposal_arguments import PLACEHOLDER_REFUSED, contains_placeholder
            if contains_placeholder(arguments):
                raise DriverError(PLACEHOLDER_REFUSED)
        if inspect.iscoroutinefunction(handler):
            result = await handler(user, chat, arguments, trust_class)
        else:
            result = await sync_to_async(handler)(user, chat, arguments, trust_class)
        if inspect.isawaitable(result):
            result = await result
        from ..hooks import ToolResult
        if isinstance(result, ToolResult):
            if not isinstance(result.validity_reference, str) or not result.validity_reference:
                raise ValueError("invalid validity reference")
            content, sources = result.content, result.sources
            if validity_references is not None:
                validity_references.append(result.validity_reference)
        else:
            content, sources = result
        if not isinstance(sources, list):
            raise ValueError
        from ..disclosure import contains_protected
        has_protected = contains_protected(content)
        if defer_protected and has_protected:
            # The caller (MCP egress in Context mode) prepares payload nodes itself and bounds the result.
            return content, sources
        from ..masking_contract import MODES, masking_contract
        if (disclosure is not None and getattr(disclosure, "workload", None) == "chat"
                and masking_contract() == MODES):
            # Modes contract: the tool's mandatory rules apply in Standard and in Context alike.
            content = await disclosure.prepare_tool_content(content, getattr(tool, "masking", ()))
            if has_protected:
                sources = []
            if not native_content and not isinstance(content, str):
                content = str(content)
        elif has_protected:
            if disclosure is None:
                raise DriverError("protected_content_unavailable")
            content = await prepare_provider_text(content, disclosure)
            sources = []
        elif not native_content:
            content = str(content)
        from ..limits import get_limit
        if native_content and not isinstance(content, str):
            bounded_content = json.dumps(content, ensure_ascii=False, allow_nan=False)
        else:
            bounded_content = content
        if len(bounded_content.encode("utf-8")) > get_limit("max_prompt_bytes"):
            raise DriverError("prompt_too_long")  # a tool result must not push a later provider call past the prompt bound
        return content, sources
    except DriverError:
        raise
    except Exception as exc:
        if native_content:
            raise DriverError("protected_content_unavailable") from None
        if disclosure is not None:
            raise DriverError("provider_error") from None
        raise DriverError("provider_error") from exc


async def prepare_provider_text(value, disclosure):
    from ..disclosure import contains_protected

    if not contains_protected(value):
        return value
    if disclosure is None:
        raise DriverError("protected_content_unavailable")
    masked = await disclosure.prepare(value)
    if isinstance(masked, str):
        return masked
    return json.dumps(masked, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


async def prepare_disclosure(disclosure, user, chat, system, messages, execution, route=None):
    from ..disclosure import DisclosureSession, contains_protected

    wrapped = contains_protected(system) or contains_protected(messages)
    if wrapped and disclosure is None:
        from .. import disclosure as disclosure_module
        disclosure = disclosure_module.open_session(
            user, chat, workload="chat" if chat is not None else "completion", route=route)
    if disclosure is not None and execution is not None and (wrapped or disclosure.active):
        raise DriverError("protected_content_unavailable")
    if wrapped:
        system = await prepare_provider_text(system, disclosure)
        messages = [
            {**row, "content": await prepare_provider_text(row["content"], disclosure)}
            if isinstance(row, dict) and "content" in row else row
            for row in messages
        ]
        if contains_protected(messages):
            raise DriverError("protected_content_unavailable")
    return disclosure, system, messages


async def disclosure_client(client, disclosure, authorize, cancel_event):
    if authorize is not None and not await authorize():
        raise DriverError("access_lost")
    if disclosure is not None and disclosure._mode is not None and not disclosure.active:
        await disclosure.recheck()
    if disclosure is not None and disclosure.active:
        with_options = getattr(client, "with_options", None)
        if not callable(with_options):
            raise DriverError("protected_content_unavailable")
        client = with_options(max_retries=0)
        if authorize is not None and not await authorize():
            raise DriverError("access_lost")
        await disclosure.recheck()
        if cancel_event and cancel_event.is_set():
            raise DriverError("cancelled")
    return client


def tool_specs(tools):
    return [{"name": t.name, "description": t.description, "parameters": t.input_schema} for t in tools]


def arguments_json(value):
    try:
        result = json.loads(value or "{}")
    except (TypeError, ValueError) as exc:
        raise DriverError("invalid_output") from exc
    if not isinstance(result, dict):
        raise DriverError("invalid_output")
    return result
