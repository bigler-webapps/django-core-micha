"""Anthropic Messages driver with native tool use; every request passes the ai_guard."""
import json
from types import SimpleNamespace
from .base import (DEFAULT_MAX_OUTPUT_TOKENS, DriverError, open_call, pop_billing,
                   invoke_tool, map_effort, tool_specs, log_provider_error, log_protected_provider_error,
                   estimate_tokens, disclosure_client, prepare_disclosure)


class AnthropicDriver:
    def __init__(self, client=None):
        self.client = client

    async def stream(self, *, model, messages, system="", tools=(), user=None, chat=None,
                     effort="medium", cancel_event=None, max_tool_calls=12,
                     max_tokens=DEFAULT_MAX_OUTPUT_TOKENS, response_schema=None, **kwargs):
        if self.client is None:
            raise DriverError("not_configured")
        billing_reference, billing_purpose, billing_requests = pop_billing(kwargs)
        disclosure, system, rows = await prepare_disclosure(
            kwargs.pop("disclosure", None), user, chat, system, list(messages), route="anthropic_api")
        specs =[{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]}
                 for t in tool_specs(tools)]
        tool_map = {t.name: t for t in tools}
        referenced_results = []
        authorize = kwargs.pop("authorize", None)
        calls = 0
        try:
            if cancel_event and cancel_event.is_set():
                raise DriverError("cancelled")
            while True:
                from ..tool_validity import redact_results
                await redact_results(chat, user, referenced_results)
                if cancel_event and cancel_event.is_set():
                    raise DriverError("cancelled")
                def create(client):
                    output_config = {"effort": map_effort("anthropic_api", effort)}
                    if response_schema is not None:
                        output_config["format"] = {"type": "json_schema", "schema": response_schema}
                    options = {"model": model, "system": system, "messages": rows,
                        "max_tokens": max_tokens, "output_config": output_config}
                    if specs:
                        options["tools"] = list(specs)  # the field is left out without tools: null is refused
                    return client.messages.stream(**options)
                prompt_bytes = len(json.dumps(rows, ensure_ascii=False).encode()) + len(system.encode())
                input_estimate, _ = estimate_tokens(prompt_bytes, max_tokens)
                call = await open_call(user, model, reference=billing_reference, purpose=billing_purpose,
                    requests=billing_requests, max_input_tokens=input_estimate, max_output_tokens=max_tokens)
                try:
                    client = await disclosure_client(self.client, disclosure, authorize, cancel_event)
                    stream_context = create(client)
                    call.sent = True
                    async with stream_context as stream:
                        async for text in stream.text_stream:
                            if text:
                                yield {"type": "delta", "text": text}
                        msg = await stream.get_final_message()
                    from django_core_micha.extraction.drivers._common import usage_from_response
                    normalized_usage = usage_from_response(SimpleNamespace(usage=getattr(msg, "usage", None)))
                    await call.settle({"input_tokens": normalized_usage.input_tokens,
                        "output_tokens": normalized_usage.output_tokens,
                        "cache_read_tokens": normalized_usage.cache_read_tokens,
                        "cache_write_tokens": normalized_usage.cache_write_tokens}, reported=normalized_usage.reported)
                except BaseException as exc:
                    await call.abort(exc)
                    raise
                yield {"type": "usage", "usage": {"input_tokens": normalized_usage.input_tokens,
                    "output_tokens": normalized_usage.output_tokens,
                    "cache_read_tokens": normalized_usage.cache_read_tokens,
                    "cache_write_tokens": normalized_usage.cache_write_tokens},
                    "usage_reported": normalized_usage.reported}
                content_blocks = list(getattr(msg, "content", []) or [])
                blocks = [b for b in content_blocks if (b.get("type") if isinstance(b, dict) else getattr(b, "type", None)) == "tool_use"]
                def plain(block):
                    if isinstance(block, dict): return block
                    if hasattr(block, "model_dump"): return block.model_dump(exclude_none=True)
                    return {key: getattr(block, key) for key in
                        ("type", "id", "name", "input", "text", "tool_use_id", "content", "is_error")
                        if hasattr(block, key)}
                if not blocks:
                    return
                rows.append({"role": "assistant", "content": [plain(block) for block in content_blocks]})
                for block in blocks:
                    calls += 1
                    name = block.get("name") if isinstance(block, dict) else block.name
                    block_id = block.get("id") if isinstance(block, dict) else block.id
                    arguments = block.get("input", {}) if isinstance(block, dict) else block.input
                    if calls > max_tool_calls or name not in tool_map:
                        raise DriverError("security_violation")
                    tool = tool_map[name]
                    yield {"type": "tool", "phase": "start", "name": tool.name, "label": tool.label}
                    refs = []
                    content, sources = await invoke_tool(tool, user, chat, arguments, "cloud",
                        disclosure=disclosure, validity_references=refs)
                    yield {"type": "tool", "phase": "end", "name": tool.name, "label": tool.label, "sources": sources}
                    result_blocks = [{"type": "tool_result", "tool_use_id": block_id, "content": content}]
                    if refs:
                        referenced_results.append((result_blocks[0], "content", refs[0]))
                    rows.append({"role": "user", "content": result_blocks})
        except DriverError:
            raise
        except Exception as exc:
            if disclosure is not None and disclosure.active:
                log_protected_provider_error("anthropic_api", exc)
            else:
                log_provider_error("anthropic_api", model, exc)
            code = "quota_exceeded" if getattr(exc, "status_code", None) == 429 else "provider_error"
            error = DriverError(code)
            if disclosure is not None and disclosure.active:
                raise error from None
            raise error from exc
