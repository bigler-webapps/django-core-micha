"""A failed MCP action leaves exactly one safe warning behind."""
import logging

import pytest

from django_core_micha.assistant import mcp_protocol, mcp_service
from django_core_micha.assistant.drivers.base import DriverError
from django_core_micha.assistant.mcp_oauth import MCPError

from .mcp_test_support import authorize_and_issue_token
from .test_mcp_actions import mcp_request

pytestmark = pytest.mark.django_db(transaction=True)

MARK = "marked-secret-value"
UNAVAILABLE = {"content": [{"type": "text", "text": "Action unavailable."}], "isError": True}


@pytest.fixture
def token(mcp_setup):
    result, issued, _ = authorize_and_issue_token(
        mcp_setup["user"], group_ids=["records", "writes"], effects=["read", "propose"])
    assert result.status_code == 302
    return issued["token"]


def call(token, caplog, name, arguments):
    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        response = mcp_request(token, "tools/call", {"name": name, "arguments": arguments})
    warnings = [record.getMessage() for record in caplog.records
                if record.levelno >= logging.WARNING]
    assert MARK not in caplog.text
    return response.json(), warnings


@pytest.mark.parametrize("name,arguments,code", [
    ("restricted_record", {"note": MARK}, "action_unavailable"),
    ("read_record", {"project": MARK}, "invalid_arguments"),
])
def test_protocol_error_of_the_service_logs_its_origin_code(token, caplog, name, arguments, code):
    body, warnings = call(token, caplog, name, arguments)
    assert body["result"] == UNAVAILABLE
    assert warnings == [f"MCP action failed name={name} code={code}"]


@pytest.mark.parametrize("error,code", [
    (DriverError("execution_output_invalid", MARK), "execution_output_invalid"),
    (MCPError("catalogue_unavailable"), "catalogue_unavailable"),
    (DriverError(f"{MARK} with spaces"), "<invalid>"),
])
def test_action_error_logs_one_line_without_the_exception_text(token, caplog, monkeypatch, error, code):
    async def fail(*_args):
        raise error
    monkeypatch.setattr(mcp_protocol, "invoke_mcp_action", fail)
    body, warnings = call(token, caplog, "read_record", {"note": MARK})
    assert body["result"] == UNAVAILABLE
    assert warnings == [f"MCP action failed name=read_record code={code}"]


def test_placeholder_refusal_is_logged(token, caplog):
    body, warnings = call(token, caplog, "write_record", {"note": f"[MASKED] {MARK}"})
    assert body["result"]["structuredContent"] == {"error": "proposal_placeholder_refused"}
    assert warnings == ["MCP action failed name=write_record code=proposal_placeholder_refused"]


def test_odd_name_is_not_logged(token, caplog):
    body, warnings = call(token, caplog, f"{MARK}\nforged line", {})
    assert body["result"] == UNAVAILABLE
    assert warnings == ["MCP action failed name=<invalid> code=action_unavailable"]


def test_json_rpc_errors_name_the_action_in_their_one_line(token, caplog, monkeypatch):
    body, warnings = call(token, caplog, "read_record", [MARK])
    assert body["error"] == {"code": -32602, "message": "Invalid parameters."}
    assert len(warnings) == 1 and "code=-32602" in warnings[0] and warnings[0].endswith("name=read_record")

    async def crash(*_args):
        raise RuntimeError(MARK)
    monkeypatch.setattr(mcp_protocol, "invoke_mcp_action", crash)
    body, warnings = call(token, caplog, "read_record", {})
    assert body["error"] == {"code": -32603, "message": "Request failed."}
    assert len(warnings) == 1 and "code=-32603" in warnings[0] and warnings[0].endswith("name=read_record")


def test_refusal_of_the_recheck_during_the_call_logs_its_origin_code(token, caplog, monkeypatch):
    real, checks = mcp_service._validate_arguments, []

    def refuse_the_recheck(*args):
        checks.append(args)
        if len(checks) == 2:  # the authorization check that runs inside the tool call
            raise MCPError("connection_revoked")
        return real(*args)
    monkeypatch.setattr(mcp_service, "_validate_arguments", refuse_the_recheck)
    body, warnings = call(token, caplog, "read_record", {})
    assert body["result"] == UNAVAILABLE
    assert warnings == ["MCP action failed name=read_record code=connection_revoked"]
    assert len(checks) == 2


def test_an_oversized_answer_to_a_failed_action_still_logs_one_line(token, caplog, monkeypatch):
    async def fail(*_args):
        raise DriverError("execution_output_invalid")
    monkeypatch.setattr(mcp_protocol, "invoke_mcp_action", fail)
    monkeypatch.setattr(mcp_protocol, "MAX_MCP_RESPONSE_BYTES", 10)
    body, warnings = call(token, caplog, "read_record", {})
    assert body["error"] == {"code": -32603, "message": "Request failed."}
    assert len(warnings) == 1 and "code=-32603" in warnings[0] and warnings[0].endswith("name=read_record")


def test_successful_call_writes_no_warning(token, caplog):
    body, warnings = call(token, caplog, "read_record", {})
    assert body["result"]["isError"] is False
    assert warnings == []
