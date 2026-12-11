"""Tolerant MCP parameters and safe error logging."""
import logging
import pytest
from .test_mcp_actions import issue, mcp_request

pytestmark = pytest.mark.django_db(transaction=True)


def test_list_tolerates_metadata(mcp_setup):
    token = issue(mcp_setup)["token"]
    for params in (None, {"_meta": {}}, {"_meta": {}, "cursor": None}):
        assert mcp_request(token, "tools/list", params).json()["result"]["tools"]
    assert mcp_request(token, "tools/list", {"cursor": "next"}).json()["error"]["code"] == -32602


def test_call_tolerates_metadata_and_validates_required_arguments(mcp_setup):
    token = issue(mcp_setup)["token"]
    response = mcp_request(token, "tools/call", {"name": "read_record", "arguments": {}, "_meta": {"ignored": True}})
    assert response.json()["result"]["isError"] is False
    assert mcp_setup["calls"]
    for params in ({"arguments": {}}, {"name": "read_record", "arguments": []}):
        assert mcp_request(token, "tools/call", params).json()["error"]["code"] == -32602


def test_error_logs_sanitized_names(mcp_setup, caplog):
    token = issue(mcp_setup)["token"]
    with caplog.at_level(logging.WARNING, logger="django_core_micha.assistant.mcp_protocol"):
        mcp_request(token, "tools/call", {"bad\nkey": "secret", "arguments": {}})
        mcp_request(token, "bad\nmethod", {})
    assert "method=tools/call code=-32602" in caplog.text
    assert "arguments" in caplog.text and "<invalid>" in caplog.text
    assert "method=<invalid> code=-32601" in caplog.text
    assert "secret" not in caplog.text
