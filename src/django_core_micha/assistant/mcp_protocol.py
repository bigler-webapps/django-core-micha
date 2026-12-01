"""Bounded JSON-RPC Streamable HTTP surface for app-owned read actions."""

import json

from asgiref.sync import async_to_sync
from django.core.exceptions import RequestDataTooBig
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .drivers.base import DriverError
from .mcp_auth import MCPBearerAuthentication
from .mcp_actions import available_actions
from .mcp_oauth import MAX_TOOL_ARGUMENT_BYTES, MCPError
from .mcp_service import invoke_mcp_action
from .mcp_views import MCPBaseView


MAX_MCP_REQUEST_BYTES = MAX_TOOL_ARGUMENT_BYTES + 16 * 1024
MAX_MCP_RESPONSE_BYTES = 1024 * 1024
SUPPORTED_PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}


def _object_without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _rpc_error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": code, "message": message}}


def _safe_result_text(text):
    try:
        return json.loads(text, parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()))
    except (TypeError, ValueError):
        return text


def _tool_projection(tool):
    schema = tool.input_schema
    encoded = json.dumps(schema, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > 16 * 1024:
        raise MCPError("catalogue_unavailable")
    return {
        "name": tool.name,
        "title": tool.label,
        "description": tool.description,
        "inputSchema": schema,
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    }


class MCPTransportView(MCPBaseView):
    authentication_classes = [MCPBearerAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        content_type = request.META.get("CONTENT_TYPE", "").split(";", 1)[0].lower()
        try:
            content_length = int(request.META.get("CONTENT_LENGTH") or 0)
        except (TypeError, ValueError):
            content_length = MAX_MCP_REQUEST_BYTES + 1
        if content_type != "application/json" or content_length > MAX_MCP_REQUEST_BYTES:
            return Response(_rpc_error(None, -32600, "Invalid request."), status=400)
        try:
            body = request.body
        except RequestDataTooBig:
            return Response(_rpc_error(None, -32600, "Invalid request."), status=400)
        if len(body) > MAX_MCP_REQUEST_BYTES:
            return Response(_rpc_error(None, -32600, "Invalid request."), status=400)
        try:
            message = json.loads(body, object_pairs_hook=_object_without_duplicates,
                                 parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()))
        except (UnicodeDecodeError, ValueError, TypeError):
            return Response(_rpc_error(None, -32700, "Invalid JSON."), status=400)
        if not isinstance(message, dict) or set(message) - {"jsonrpc", "id", "method", "params"}:
            return Response(_rpc_error(None, -32600, "Invalid request."), status=400)
        request_id = message.get("id")
        if ("id" in message and (isinstance(request_id, bool)
                or not isinstance(request_id, (str, int))
                or (isinstance(request_id, str) and len(request_id) > 128))):
            return Response(_rpc_error(None, -32600, "Invalid request."), status=400)
        if message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return Response(_rpc_error(request_id, -32600, "Invalid request."), status=400)
        params = message.get("params", {})
        if not isinstance(params, dict):
            return Response(_rpc_error(request_id, -32602, "Invalid parameters."), status=400)
        if "id" not in message:
            if message["method"] in {"notifications/initialized", "notifications/cancelled"}:
                return Response(status=202)
            return Response(_rpc_error(None, -32600, "Invalid request."), status=400)
        try:
            result = self._dispatch_method(request, message["method"], params)
            response = {"jsonrpc": "2.0", "id": request_id, "result": result}
        except _RPCFailure as failure:
            response = _rpc_error(request_id, failure.code, failure.message)
        except Exception:
            response = _rpc_error(request_id, -32603, "Request failed.")
        try:
            encoded = json.dumps(response, ensure_ascii=False, allow_nan=False,
                                 separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError):
            response = _rpc_error(request_id, -32603, "Request failed.")
            encoded = json.dumps(response, separators=(",", ":")).encode("utf-8")
        if len(encoded) > MAX_MCP_RESPONSE_BYTES:
            response = _rpc_error(request_id, -32603, "Request failed.")
        output = Response(response)
        output["Cache-Control"] = "no-store"
        return output

    def _dispatch_method(self, request, method, params):
        if method == "initialize":
            requested = params.get("protocolVersion")
            protocol = (requested if isinstance(requested, str) and requested in SUPPORTED_PROTOCOLS
                        else "2025-03-26")
            if not isinstance(params.get("clientInfo"), dict):
                raise _RPCFailure(-32602, "Invalid parameters.")
            return {
                "protocolVersion": protocol,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "django-core-micha", "version": "1"},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            if set(params) - {"cursor"} or params.get("cursor") is not None:
                raise _RPCFailure(-32602, "Invalid parameters.")
            try:
                _connection, _user, tools = available_actions(request.auth.connection_id, request.user.pk)
                return {"tools": [_tool_projection(tool) for tool in tools.values()]}
            except MCPError:
                raise _RPCFailure(-32000, "Request unavailable.") from None
        if method == "tools/call":
            if set(params) != {"name", "arguments"} or not isinstance(params.get("name"), str):
                raise _RPCFailure(-32602, "Invalid parameters.")
            arguments = params.get("arguments")
            if not isinstance(arguments, dict):
                raise _RPCFailure(-32602, "Invalid parameters.")
            try:
                text, citations = async_to_sync(invoke_mcp_action)(
                    request.auth.connection_id, request.user.pk, params["name"], arguments
                )
                return {
                    "content": [{"type": "text", "text": text}],
                    "structuredContent": {"result": _safe_result_text(text), "citations": citations},
                    "isError": False,
                }
            except (MCPError, DriverError):
                return {
                    "content": [{"type": "text", "text": "Action unavailable."}],
                    "isError": True,
                }
        raise _RPCFailure(-32601, "Method not found.")


class _RPCFailure(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message
        super().__init__(message)
