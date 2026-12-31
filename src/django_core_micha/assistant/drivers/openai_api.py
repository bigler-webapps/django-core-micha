"""OpenAI Responses API driver with native function calls; every request passes the ai_guard."""
import json
from types import SimpleNamespace
from .base import (DEFAULT_MAX_OUTPUT_TOKENS, DriverError, arguments_json, invoke_tool,
                   map_effort, tool_specs, open_call, pop_billing, log_provider_error,
                   log_protected_provider_error, estimate_tokens, disclosure_client, prepare_disclosure)
from .openai_strict import is_strict_schema


class OpenAIDriver:
    def __init__(self, client=None):
        self.client = client

    async def stream(self, *, model, messages, system="", tools=(), user=None, chat=None,
                     effort="medium", cancel_event=None, max_tool_calls=12, response_schema=None, **kwargs):
        if self.client is None:
            raise DriverError("not_configured")
        billing_reference, billing_purpose, billing_requests = pop_billing(kwargs)
        tool_map = {t.name: t for t in tools}
        disclosure, system, messages = await prepare_disclosure(
            kwargs.pop("disclosure", None), user, chat, system, list(messages), route="openai_api")
        input_rows = list(messages)
        referenced_results = []
        if system:
            input_rows.insert(0, {"role": "system", "content": system})
        specs = [{"type": "function", "name": t["name"], "description": t["description"],
                  "parameters": t["parameters"], "strict": is_strict_schema(t["parameters"])}
                 for t in tool_specs(tools)]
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
                prompt_bytes = len(json.dumps(input_rows, ensure_ascii=False).encode())
                # Responses remains uncapped; reserve using the standard ceiling.
                input_estimate, _ = estimate_tokens(prompt_bytes, DEFAULT_MAX_OUTPUT_TOKENS)
                call = await open_call(user, model, reference=billing_reference, purpose=billing_purpose,
                    requests=billing_requests, max_input_tokens=input_estimate,
                    max_output_tokens=DEFAULT_MAX_OUTPUT_TOKENS)
                function_calls = {}
                final_usage = None
                completed_response = False
                try:
                    request = {"model": model, "input": input_rows, "stream": True, "store": False,
                        "reasoning": {"effort": map_effort("openai_api", effort)}}
                    if specs:
                        request["tools"] = list(specs)  # the field is left out without tools, never sent as null
                    if response_schema is not None:
                        request["text"] = {"format": {"type": "json_schema", "name": "completion",
                            "strict": True, "schema": response_schema}}
                    client = await disclosure_client(self.client, disclosure, authorize, cancel_event)
                    call.sent = True
                    stream = await client.responses.create(**request)
                    async for event in stream:
                        kind = getattr(event, "type", "")
                        if kind == "response.output_text.delta":
                            yield {"type": "delta", "text": event.delta}
                        elif kind == "response.function_call_arguments.delta":
                            function_calls.setdefault(getattr(event, "item_id", ""), {"id": getattr(event, "item_id", ""),
                                "name": getattr(event, "name", ""), "arguments": ""})["arguments"] += event.delta
                        elif kind == "response.output_item.added" and getattr(getattr(event, "item", None), "type", None) == "function_call":
                            item = event.item
                            function_calls[item.id] = {"id": item.call_id, "name": item.name,
                                "arguments": getattr(item, "arguments", "")}
                        elif kind == "response.completed":
                            response = getattr(event, "response", None)
                            completed_response = response is not None
                            final_usage = getattr(response, "usage", None)
                            output = getattr(response, "output", []) or []
                            for item in output:
                                if getattr(item, "type", None) == "function_call":
                                    function_calls[item.id] = {"id": item.call_id, "name": item.name,
                                        "arguments": getattr(item, "arguments", "")}
                    if not completed_response:
                        raise DriverError("invalid_output")
                    from django_core_micha.extraction.drivers._common import usage_from_response
                    normalized_usage = usage_from_response(SimpleNamespace(usage=final_usage))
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
                if not function_calls:
                    return
                for call in function_calls.values():
                    calls += 1
                    if calls > max_tool_calls or call["name"] not in tool_map:
                        raise DriverError("security_violation")
                    tool = tool_map[call["name"]]
                    yield {"type": "tool", "phase": "start", "name": tool.name, "label": tool.label}
                    refs = []
                    content, sources = await invoke_tool(tool, user, chat, arguments_json(call["arguments"]),
                        "cloud", disclosure=disclosure, validity_references=refs)
                    yield {"type": "tool", "phase": "end", "name": tool.name, "label": tool.label, "sources": sources}
                    input_rows.extend([{"type": "function_call", "call_id": call["id"], "name": call["name"],
                        "arguments": call["arguments"]}, {"type": "function_call_output", "call_id": call["id"], "output": content}])
                    if refs:
                        referenced_results.append((input_rows[-1], "output", refs[0]))
        except DriverError:
            raise
        except Exception as exc:
            if disclosure is not None and disclosure.active:
                log_protected_provider_error("openai_api", exc)
            else:
                log_provider_error("openai_api", model, exc)
            code = "quota_exceeded" if getattr(exc, "status_code", None) == 429 else "provider_error"
            error = DriverError(code)
            if disclosure is not None and disclosure.active:
                raise error from None
            raise error from exc
