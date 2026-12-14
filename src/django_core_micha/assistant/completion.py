"""Non-persistent, single provider completions for app services."""
import asyncio
import json
import re
import shutil
import uuid
from dataclasses import dataclass
from types import SimpleNamespace

from asgiref.sync import async_to_sync, sync_to_async
from .catalogue import entries, entry_by_id, entry_usable, validate
from .credentials import resolve_credential
from .drivers.base import DriverError
from .limits import get_limit
from .turns import _make_driver
from .structured import check_schema, validation_error
from django_core_micha.ai_policy.policy import policy_enabled
from django_core_micha.ai_policy.resolver import resolve_workload


def _managed_completion(user, project, entry, revision, effort, expected=None, workload="completion"):
    """Resolve a managed completion from its workload-specific binding."""
    from django.conf import settings
    from django_core_micha.ai_policy.group_selection import resolve_group_selection
    from django_core_micha.ai_policy.resolver import (ResolvedWorkload, credential_setting,
        source_config, source_label)
    row = resolve_group_selection(user, project=project, entry=entry, revision=revision,
                                  effort=effort, workload=workload, rows=entries())
    from .group_chat_selection import _usable
    if not _usable(user, row):
        raise ValueError("invalid_selection")
    config = source_config(row["source_id"]) or {}
    setting = credential_setting(config)
    credential = getattr(settings, setting, "") if isinstance(setting, str) else ""
    if config.get("driver") != row["driver"] or (row["driver"] != "claude_cli" and not credential):
        raise ValueError("invalid_selection")
    selected = ResolvedWorkload(row=row, source_id=row["source_id"], source_label=source_label(row),
        driver=row["driver"], model=row["model"], effort=effort or row["efforts"][0],
        credential=credential, billing_source=str(config.get("billing_source") or "managed"),
        revision=revision, standard=bool(row.get("is_default")), provider=row["provider"],
        family=row["family"], capabilities=tuple(row.get("capabilities", ())))
    if expected is not None and any(getattr(expected, key, None) != getattr(selected, key)
            for key in ("source_id", "driver", "model", "effort", "revision", "provider", "family",
                        "credential", "billing_source")):
        raise ValueError("invalid_selection")
    if expected is not None and any(expected.row.get(key) != row.get(key) for key in
            ("entry_id", "grant_revision", "masking_contract", "masking_mode")):
        raise ValueError("invalid_selection")
    return selected

@dataclass(frozen=True)
class CompletionResult:
    text: str
    usage: dict
    data: object = None
    usage_reported: bool = False

async def acomplete(user, *, prompt, system="", entry=None, source=None, driver=None, model=None,
                    provider=None, family=None, effort=None, purpose="completion", response_schema=None,
                    reference="", resolved=None, project=None, policy_revision=None, dispatch_check=None):
    from . import disclosure as disclosure_module
    from .disclosure import ProtectedPayload, contains_protected
    protected =contains_protected(prompt) or contains_protected(system)
    if not protected and (not isinstance(prompt, str) or not prompt.strip()): raise DriverError("invalid_output")
    if not protected and len(prompt.encode("utf-8")) + len((system or "").encode("utf-8")) > get_limit("max_prompt_bytes"):
        raise DriverError("prompt_too_long")
    if response_schema is not None and not check_schema(response_schema): raise DriverError("invalid_schema")
    source_id = ""
    managed_binding = False
    from django.conf import settings
    group_only = getattr(settings, "DCM_AI_POLICY_GROUP_ONLY", False) is True and purpose != "extraction"
    if group_only and (not policy_enabled() or not callable(dispatch_check)):
        raise DriverError("invalid_selection")
    from .group_chat_selection import active
    if dispatch_check is not None and (not policy_enabled() or not await sync_to_async(dispatch_check)()):
        raise DriverError("invalid_selection")
    if policy_enabled():
        managed_binding = await sync_to_async(active)()
        if dispatch_check is not None and not managed_binding:
            raise DriverError("invalid_selection")
        if managed_binding:
            try:
                if any(value is not None for value in (source, driver, model, provider, family)):
                    raise ValueError("invalid_selection")
                resolved = await sync_to_async(_managed_completion)(user, project, entry, policy_revision,
                                                                     effort, resolved, workload="extraction" if purpose == "extraction" else "completion")
            except (ValueError, TypeError, KeyError) as exc:
                raise DriverError("invalid_selection") from exc
        elif resolved is None:
            try:
                resolved = await sync_to_async(resolve_workload)(user, rows=entries(), entry=entry,
                    source=source, driver=driver, model=model, provider=provider, family=family,
                    effort=effort, workload="extraction" if purpose == "extraction" else "completion", eligible=entry_usable)
            except ValueError as exc:
                raise DriverError(getattr(exc, "code", str(exc))) from exc
        driver, model, effort = resolved.driver, resolved.model, resolved.effort
        source_id, credential = resolved.source_id, resolved.credential
    else:
        if entry is not None:
            row = entry_by_id(entry)
            if row is None: raise DriverError("invalid_selection")
            driver, model = row["driver"], row["model"]
        if not driver or not model: raise DriverError("invalid_selection")
        row = next((r for r in entries() if r.get("driver") == driver and r.get("model") == model), None)
        if row is None: raise DriverError("invalid_selection")
        effort = effort or (row.get("efforts") or ["medium"])[0]
        try: validate(driver, model, effort)
        except ValueError as exc: raise DriverError("invalid_selection") from exc
        credential, _billing = resolve_credential(user, driver)
    if driver != "claude_cli" and not credential: raise DriverError("not_configured")
    from .masking_contract import MODES, masking_contract
    disclosure = None
    guard = None
    modes = False
    try:
        if masking_contract() == MODES:
            modes = True
            disclosure = disclosure_module.open_session(user, workload="completion", route=driver)
            if managed_binding and (resolved.row.get("masking_contract") != MODES or
                                    disclosure.mode() != resolved.row.get("masking_mode")):
                raise ValueError
            # Context examines every eligible string, so the whole prompt must be one declared payload: plain
            # text, or a container that mixes a payload with other strings, would bypass the detector and is
            # refused. System text stays trusted.
            if disclosure.mode() == "context" and not isinstance(prompt, ProtectedPayload):
                raise ValueError
    except Exception:
        raise DriverError("protected_content_unavailable") from None
    if modes and driver == "claude_cli":
        # The subscription route needs a trusted per-call grant, with or without protected content.
        from .subscription_route import open_guard
        guard = await open_guard(user, "completion")
    if protected:
        if driver not in ("openai_api", "anthropic_api") and not (modes and driver == "claude_cli"):
            raise DriverError("protected_content_unavailable")
        if disclosure is None:
            disclosure = disclosure_module.open_session(user, workload="completion", route=driver)
        from .drivers.base import prepare_provider_text

        prompt = await prepare_provider_text(prompt, disclosure)
        system = await prepare_provider_text(system, disclosure)
        if not isinstance(prompt, str) or not prompt.strip() or not isinstance(system, str):
            raise DriverError("protected_content_unavailable")
        if len(prompt.encode("utf-8")) + len(system.encode("utf-8")) > get_limit("max_prompt_bytes"):
            raise DriverError("prompt_too_long")
    from django.apps import apps
    subscription = managed_binding and driver == "claude_cli"
    if not subscription and apps.is_installed("django_core_micha.billing"):
        from django_core_micha.billing.services import require_ai_usage_adapter
        try:
            await sync_to_async(require_ai_usage_adapter)(getattr(user, "pk", None), source_id, purpose)
        except ValueError as exc:
            raise DriverError("accounting_unavailable") from exc
    billing_reference = str(reference or f"completion:{uuid.uuid4()}")
    client = SimpleNamespace(pk=f"completion-{uuid.uuid4()}") if driver == "claude_cli" else None
    cleanup = None
    if client:
        from .drivers.claude_cli import _session_dirs
        cleanup = _session_dirs(client.pk)[0]
    chunks, usage = [], {}
    usage_reported = False
    usage_incomplete = False
    round_in_progress = False
    provider_started = False
    structured_data = None
    try:
        provider = _make_driver(driver, credential)
        rounds = get_limit("max_repair_rounds") if response_schema is not None else 0
        current_messages = [{"role": "user", "content": prompt}]
        current_prompt = prompt
        for attempt in range(rounds + 1):
            chunks, call_usage, structured_data = [], {}, None
            round_reported = False
            payload = json.dumps({"system":system,"message":current_prompt},ensure_ascii=False)
            async with asyncio.timeout(get_limit("provider_timeout")):
                if dispatch_check is not None and (not policy_enabled() or not await sync_to_async(dispatch_check)()):
                    raise DriverError("invalid_selection")
                if managed_binding and not policy_enabled():
                    raise DriverError("invalid_selection")
                if policy_enabled():
                    active_now = await sync_to_async(active)()
                    if active_now != managed_binding:
                        raise DriverError("invalid_selection")
                    if managed_binding:
                        try:
                            await sync_to_async(_managed_completion)(user, project, entry, policy_revision,
                                                                     effort, resolved, workload="extraction" if purpose == "extraction" else "completion")
                        except (ValueError, TypeError, KeyError) as exc:
                            raise DriverError("invalid_selection") from exc
                if disclosure is not None:
                    await disclosure.recheck()
                if guard is not None:
                    await guard.recheck()
                if dispatch_check is not None and (not policy_enabled() or not await sync_to_async(dispatch_check)()):
                    raise DriverError("invalid_selection")
                provider_started = True
                round_in_progress = True
                async def authorize_route():
                    try:
                        if dispatch_check is not None and (not policy_enabled() or not await sync_to_async(dispatch_check)()):
                            return False
                        if guard is not None:
                            await guard.recheck()
                        if managed_binding:
                            if not policy_enabled() or not await sync_to_async(active)():
                                return False
                            await sync_to_async(_managed_completion)(user, project, entry, policy_revision,
                                effort, resolved, workload="extraction" if purpose == "extraction" else "completion")
                        return True
                    except Exception:
                        return False
                async for event in provider.stream(model=model, prompt=payload, messages=current_messages,
                        system=system, tools=[], user=user, chat=client, credential=credential, effort=effort,
                        **({"source_id": source_id} if source_id else {}),
                        billing_reference=billing_reference, billing_purpose=purpose,
                        cancel_event=None, session_id=None, max_tool_calls=get_limit("max_tool_calls"),
                        response_schema=response_schema,
                        **({"disclosure": disclosure} if disclosure else {}),
                        **({"authorize": authorize_route} if guard is not None or dispatch_check is not None or managed_binding else {})):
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
            round_in_progress = False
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
            usage_reported=usage_reported)
    except TimeoutError as exc: raise DriverError("timeout") from exc
    except DriverError as exc:
        if protected: raise DriverError("protected_content_unavailable") from None
        raise
    except Exception as exc:
        if protected: raise DriverError("protected_content_unavailable") from None
        raise DriverError(getattr(exc,"code","provider_error")) from exc
    finally:
        if round_in_progress:
            usage_reported = False
        if provider_started:
            from django.apps import apps
            if not subscription and apps.is_installed("django_core_micha.billing"):
                try:
                    from django_core_micha.billing.services import record_ai_call
                    billing_options = {"user":user, "provider":driver, "model":model,
                        "input_tokens":int(usage.get("input_tokens",0) or 0),
                        "output_tokens":int(usage.get("output_tokens",0) or 0),
                        "cache_read_tokens":int(usage.get("cache_read_tokens",0) or 0),
                        "cache_write_tokens":int(usage.get("cache_write_tokens",0) or 0),
                        "cache_tokens":int(usage.get("cache_tokens",0) or 0),
                        "purpose":purpose, "reference":billing_reference,
                        "source_id":source_id, "usage_reported":usage_reported}
                    await asyncio.shield(sync_to_async(record_ai_call, thread_sensitive=True)(**billing_options))
                except Exception:
                    import logging
                    logging.getLogger(__name__).error("Completion billing cost hook failed (%s)", __import__("sys").exc_info()[0].__name__)
        if cleanup is not None: shutil.rmtree(cleanup,ignore_errors=True)

def complete(user, **kwargs):
    return async_to_sync(acomplete)(user, **kwargs)
