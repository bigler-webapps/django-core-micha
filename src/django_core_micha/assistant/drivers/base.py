"""Shared provider errors, effort mapping, tool execution and the ai_guard bracket of every provider request."""
import asyncio
import inspect
import json
import logging
import re
import uuid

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


def log_protected_provider_error(driver, exc):
    """Log a failed protected call without anything the provider or the person wrote."""
    status = getattr(exc, "status_code", None)
    log.warning("Protected assistant provider failed driver=%s status=%s error=%s",
                driver, status if isinstance(status, int) else None, type(exc).__name__)


class DriverError(Exception):
    def __init__(self, code="provider_error", message=None):
        self.code = code
        self.before_init = False
        super().__init__(message or code)


# Why a call could not be admitted or paid. A failed protected call passes exactly these to its caller. The list
# is closed on purpose: a new code stays hidden there until it is added here.
REFUSAL_CODES = ("not_served", "model_not_released", "monthly_cap_reached", "insufficient_tokens", "unpriced_route",
                 "accounting_unavailable", "quota_exceeded", "project_owner_unavailable")


def protected_failure_code(exc):
    """The code a failed protected call reports: a refusal reason as it is, every other failure without detail."""
    if isinstance(exc, DriverError) and exc.code in REFUSAL_CODES:
        return exc.code
    return "protected_content_unavailable"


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


def _definitively_unbilled(exc):
    status = getattr(exc, "status_code", None)
    return isinstance(status, int) and 400 <= status < 500 and status not in {408, 409, 429}


USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


class RequestCounter:
    """The billing of one turn or completion, across tool-use rounds and driver re-runs.

    It counts the provider requests, names the project whose team pool may pay them (``team``) and notes whether
    one was paid from the user's own tokens because that pool could not cover it (``pool_fallback``).
    """

    def __init__(self, team=None):
        self.count = 0
        self.team = team
        self.pool_fallback = False

    def next(self):
        self.count += 1
        return self.count


def pop_billing(kwargs):
    """Take the accounting arguments out of a ``stream`` call: ``(reference, purpose, request counter)``."""
    reference = str(kwargs.pop("billing_reference", "") or f"call:{uuid.uuid4()}")
    purpose = str(kwargs.pop("billing_purpose", "") or "chat")
    requests = kwargs.pop("billing_requests", None)
    return reference, purpose, requests if requests is not None else RequestCounter()


async def _off_loop(function, *args, **kwargs):
    # Shielded: an accounting step that has begun completes even if the task is cancelled meanwhile.
    return await asyncio.shield(sync_to_async(function)(*args, **kwargs))


def _settle_now(call, usage):
    from django_core_micha.ai_policy import ai_guard
    from ..usage_estimate import estimated_usage
    estimated = usage is None
    if estimated:
        usage = estimated_usage(call.model, input_tokens=call.max_input_tokens,
                                max_output_tokens=call.max_output_tokens)
    ai_guard.settle(call.reference, usage_estimated=estimated, **usage)


class ModelCall:
    """One guarded provider request: reserved before it is sent, then settled or released exactly once.

    ``open_call`` reserves it. The driver sets ``sent`` right before the request leaves the process and settles
    it with the usage the provider reported. ``abort`` is the one exit for every failure: it releases a request
    that never reached the provider (or that the provider rejected without billing) and settles an estimate for
    any other.
    """

    def __init__(self, user, model, reference, max_input_tokens, max_output_tokens):
        self.user, self.model, self.reference = user, model, reference
        self.max_input_tokens, self.max_output_tokens = max_input_tokens, max_output_tokens
        self.sent = False
        self.done = False
        self.fallback_counter = None  # set by ``open_call`` when own tokens are held because the pool is short

    def _settled(self):
        self.done = True
        if self.fallback_counter is not None:
            self.fallback_counter.pool_fallback = True

    async def _account_gone(self):
        """Whether the account was deleted while the call ran: then nothing is left to charge or free."""
        from django_core_micha.ai_policy import ai_guard
        gone = await _off_loop(ai_guard.account_gone, getattr(self.user, "pk", None))
        if gone:
            log.info("AI call ended after its account was deleted; nothing is charged")
            self.done = True
        return gone

    async def settle(self, usage=None, *, reported=True):
        """Charge the reported usage; without a report the estimate is charged."""
        if self.done:
            return
        values = ({key: max(0, int(usage.get(key, 0) or 0)) for key in USAGE_KEYS}
                  if usage is not None and reported else None)
        try:
            await _off_loop(_settle_now, self, values)
        except Exception as exc:
            if await self._account_gone():
                return
            log.error("AI call could not be settled (%s)", type(exc).__name__)
            raise DriverError("accounting_unavailable") from exc
        self._settled()

    async def release(self, reason):
        if self.done:
            return
        from django_core_micha.ai_policy import ai_guard
        try:
            await _off_loop(ai_guard.release, self.reference, reason=reason)
        except Exception:
            if await self._account_gone():
                return
            raise
        self.done = True

    async def abort(self, exc):
        """Close the request after a failure; the failure being handled stays the one that escapes."""
        if self.done:
            return
        try:
            if self.sent and not _definitively_unbilled(exc):
                await _off_loop(_settle_now, self, None)
                self._settled()
            else:
                await self.release("provider_rejected" if self.sent else "not_sent")
        except Exception as accounting_exc:
            if await self._account_gone():
                return
            log.error("AI call could not be closed (%s)", type(accounting_exc).__name__)


async def open_call(user, model, *, reference, purpose, requests, max_input_tokens, max_output_tokens):
    """Reserve the next request of ``reference``; a refusal reaches the user as ``DriverError(<code>)``."""
    from django_core_micha.ai_policy import ai_guard
    call = ModelCall(user, model, f"{reference}:{requests.next()}", max_input_tokens, max_output_tokens)
    try:
        held = await _off_loop(ai_guard.reserve, user, reference=call.reference, purpose=purpose, model=model,
                               max_input_tokens=max_input_tokens, max_output_tokens=max_output_tokens,
                               team=requests.team)
        if getattr(held, "status", "reserved") != "reserved":
            # The guard returns the row of a reference it already knows: a second provider call under it would go unbilled.
            raise ValueError("ai_guard_reference_reused")
    except ai_guard.AIUsageDenied as exc:
        raise DriverError(exc.code) from None
    except asyncio.CancelledError as exc:
        await call.abort(exc)  # the reservation may have been made while the task was cancelled
        raise
    except Exception as exc:
        log.error("AI call could not be reserved (%s)", type(exc).__name__)
        raise DriverError("accounting_unavailable") from exc
    if getattr(held, "pool_fallback", False):
        call.fallback_counter = requests
    return call


async def invoke_tool(tool, user, chat, arguments, trust_class, *, disclosure=None,
                      authorization_check=None, native_content=False, validity_references=None):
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
        if disclosure is not None and getattr(disclosure, "workload", None) == "chat":
            # Chat tool output: the tool's mandatory field rules apply under Standard masking.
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


async def prepare_disclosure(disclosure, user, chat, system, messages, route=None):
    from ..disclosure import contains_protected

    wrapped = contains_protected(system) or contains_protected(messages)
    if wrapped and disclosure is None:
        from .. import disclosure as disclosure_module
        disclosure = disclosure_module.open_session(
            user, chat, workload="chat" if chat is not None else "completion", route=route)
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
