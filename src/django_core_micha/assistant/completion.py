"""Non-persistent, single provider completions for app services."""
import asyncio
import json
import re
import shutil
import uuid
from dataclasses import dataclass
from types import SimpleNamespace

from contextlib import aclosing

from asgiref.sync import async_to_sync, sync_to_async
from . import model_choice
from .drivers.base import DriverError, RequestCounter, protected_failure_code
from .limits import get_limit
from .turns import _make_driver
from .structured import check_schema, validation_error
from .warmup import wait_for_route


@dataclass(frozen=True)
class CompletionResult:
    text: str
    usage: dict
    data: object = None
    usage_reported: bool = False
    pool_fallback: bool = False  # own tokens paid a request because the team pool could not cover it

async def acomplete(user, *, prompt, system="", model=None, effort=None, purpose="completion",
                    response_schema=None, reference="", resolved=None, team=None, route_chat=None):
    """One completion. ``route_chat`` is the stored chat it works for (its title or summary), so that the app's
    subscription rule of that chat applies; a completion an app starts itself has none."""
    from . import disclosure as disclosure_module
    from .disclosure import contains_protected
    protected =contains_protected(prompt) or contains_protected(system)
    if not protected and (not isinstance(prompt, str) or not prompt.strip()): raise DriverError("invalid_output")
    if not protected and len(prompt.encode("utf-8")) + len((system or "").encode("utf-8")) > get_limit("max_prompt_bytes"):
        raise DriverError("prompt_too_long")
    if response_schema is not None and not check_schema(response_schema): raise DriverError("invalid_schema")
    if resolved is None:
        try:
            resolved = await sync_to_async(model_choice.resolve)(user, model, effort, chat=route_chat)
        except ValueError as exc:
            raise DriverError(getattr(exc, "code", str(exc))) from exc
    driver, model, effort, credential = resolved.driver, resolved.model, resolved.effort, resolved.credential
    if driver != "claude_cli" and not credential: raise DriverError("not_configured")
    disclosure = None
    guard = None
    try:
        from django.conf import settings
        from .masking_modes import capability_declared
        categories = bool(getattr(settings, "DCM_ASSISTANT_PROTECTED_CATEGORIES", {}))
        if protected or categories or capability_declared():
            # Standard masking: the workload and route must resolve against the declared capability, else the call is refused.
            disclosure = disclosure_module.open_session(user, workload="completion", route=driver)
            disclosure.mode()
    except Exception:
        raise DriverError("protected_content_unavailable") from None
    if driver == "claude_cli" and disclosure is not None:
        # Under masking the subscription route needs a trusted per-call grant, with or without protected content.
        from .subscription_route import open_guard
        guard = await open_guard(user, "completion", route_chat=route_chat)
    if protected:
        if driver not in ("openai_api", "anthropic_api", "claude_cli"):
            raise DriverError("protected_content_unavailable")
        from .drivers.base import prepare_provider_text

        prompt = await prepare_provider_text(prompt, disclosure)
        system = await prepare_provider_text(system, disclosure)
        if not isinstance(prompt, str) or not prompt.strip() or not isinstance(system, str):
            raise DriverError("protected_content_unavailable")
        if len(prompt.encode("utf-8")) + len(system.encode("utf-8")) > get_limit("max_prompt_bytes"):
            raise DriverError("prompt_too_long")
    billing_reference = str(reference or f"completion:{uuid.uuid4()}")
    billing_requests = RequestCounter(team)  # every provider request, repair rounds included, is its own reference
    client = SimpleNamespace(pk=f"completion-{uuid.uuid4()}") if driver == "claude_cli" else None
    cleanup = None
    if client:
        from .drivers.claude_cli import _session_dirs
        cleanup = _session_dirs(client.pk)[0]
    chunks, usage = [], {}
    usage_reported = False
    usage_incomplete = False
    structured_data = None
    try:
        await wait_for_route(driver)
        provider = _make_driver(driver, credential)
        rounds = get_limit("max_repair_rounds") if response_schema is not None else 0
        current_messages = [{"role": "user", "content": prompt}]
        current_prompt = prompt
        for attempt in range(rounds + 1):
            chunks, call_usage, structured_data = [], {}, None
            round_reported = False
            payload = json.dumps({"system":system,"message":current_prompt},ensure_ascii=False)
            async with asyncio.timeout(get_limit("provider_timeout")):
                if disclosure is not None:
                    await disclosure.recheck()
                if guard is not None:
                    await guard.recheck()
                async def authorize_route():
                    try:
                        if guard is not None:
                            await guard.recheck()
                        return True
                    except Exception:
                        return False
                async with aclosing(provider.stream(model=model, prompt=payload, messages=current_messages,
                        system=system, tools=[], user=user, chat=client, credential=credential, effort=effort,
                        billing_reference=billing_reference, billing_purpose=purpose,
                        billing_requests=billing_requests,
                        cancel_event=None, session_id=None, max_tool_calls=get_limit("max_tool_calls"),
                        response_schema=response_schema,
                        **({"disclosure": disclosure} if disclosure else {}),
                        **({"authorize": authorize_route} if guard is not None else {}))) as events:
                    async for event in events:
                        if event.get("type")=="delta":
                            chunks.append(event.get("text", ""))
                            if sum(len(part.encode("utf-8")) for part in chunks)>get_limit("max_output_bytes"):
                                raise DriverError("invalid_output")
                        elif event.get("type")=="usage":
                            reported = event.get("usage", {}) or {}
                            call_usage.update(reported)
                            if event.get("usage_reported", reported.get("reported", True)):
                                round_reported = True
                            else:
                                usage_incomplete = True
                        elif event.get("type")=="structured":
                            structured_data = event.get("data")
                            # a structured frame is output too: the same cap as text deltas
                            if len(json.dumps(structured_data, ensure_ascii=False).encode("utf-8"))>get_limit("max_output_bytes"):
                                raise DriverError("invalid_output")
            usage_incomplete = usage_incomplete or not round_reported
            usage_reported = not usage_incomplete
            for key, value in call_usage.items():
                if key in {"input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "cache_tokens"}:
                    usage[key] = int(usage.get(key, 0) or 0) + int(value or 0)
                elif key != "reported":
                    usage[key] = value
            text = "".join(chunks)
            if response_schema is None:
                break
            data = structured_data
            error = None
            if data is None:
                candidate = text.strip()
                match = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", candidate, flags=re.DOTALL | re.IGNORECASE)
                if match:
                    candidate = match.group(1).strip()
                try:
                    # NaN/Infinity are not JSON; Python's parser would accept them
                    data = json.loads(candidate, parse_constant=lambda name: (_ for _ in ()).throw(ValueError(name)))
                except (TypeError, ValueError):
                    error = "$: answer is not valid JSON"
            if error is None and not isinstance(data, dict):
                error = "$: answer must be a JSON object"
            if error is None:
                error = validation_error(data, response_schema)
            if error is None:
                break
            if attempt >= rounds:
                raise DriverError("invalid_output")
            previous = text if text else json.dumps(data, ensure_ascii=False)
            repair = f"Your previous answer did not match the required JSON schema: {error}. Answer again with only the JSON object."
            if protected:
                repair = "Your previous answer did not match the required JSON schema. Answer again with only the JSON object."
                current_messages = [{"role": "user", "content": f"{prompt}\n\n{repair}"}]
                if driver == "claude_cli":
                    # The CLI reads `current_prompt`; a protected repair repeats the prepared prompt, never the answer.
                    current_prompt = f"{prompt}\n\n{repair}"
            elif driver == "claude_cli":
                current_prompt = f"{prompt}\n\n{previous}\n\n{repair}"
            else:
                current_messages = [{"role": "user", "content": prompt}, {"role": "assistant", "content": previous}, {"role": "user", "content": repair}]
        if guard is not None:
            # An answer produced after the grant or a release lapsed is never returned.
            await guard.recheck()
            if disclosure is not None:
                await disclosure.recheck()
        return CompletionResult(text, usage, structured_data if response_schema is None else data,
            usage_reported=usage_reported, pool_fallback=billing_requests.pool_fallback)
    except TimeoutError as exc: raise DriverError("timeout") from exc
    except DriverError as exc:
        if protected: raise DriverError(protected_failure_code(exc)) from None
        raise
    except Exception as exc:
        if protected: raise DriverError("protected_content_unavailable") from None
        raise DriverError(getattr(exc,"code","provider_error")) from exc
    finally:
        if cleanup is not None: shutil.rmtree(cleanup,ignore_errors=True)

def complete(user, **kwargs):
    return async_to_sync(acomplete)(user, **kwargs)
