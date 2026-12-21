"""Arguments of a propose tool must not carry masking placeholders, over MCP and in the app."""
import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APIClient

from django_core_micha.assistant import group_grants, hooks
from django_core_micha.assistant.drivers.base import DriverError, invoke_tool
from django_core_micha.assistant.models import AssistantChat
from django_core_micha.assistant.proposal_arguments import PLACEHOLDER_REFUSED, contains_placeholder

from .mcp_test_support import authorize_and_issue_token

pytestmark = pytest.mark.django_db(transaction=True)

TOKEN = "[NAME_" + "0123456789abcdef" * 2 + "]"


def _nested(leaf, depth):
    value = leaf
    for _ in range(depth):
        value = {"level": [value, "plain"]}
    return value


# Within the MCP argument depth limit (16 containers), so the placeholder check is what refuses them.
REFUSED = [
    {"note": "[MASKED]"},
    {"note": "before [MASKED] after"},
    {"note": TOKEN},
    {"note": f"Meeting with {TOKEN}."},
    {"rows": [{"people": ["fine", {"name": TOKEN}]}]},
    {"rows": [["a", ["b", ["c", "[MASKED]"]]]]},
    _nested("[MASKED]", 7),
    _nested(TOKEN, 7),
    {TOKEN: "key carries the token"},
]
# Deeper than MCP accepts at all; the in-app surface has no such limit.
DEEP = [_nested("[MASKED]", 40), _nested(TOKEN, 300)]
ACCEPTED = [
    {},
    {"note": "ordinary text"},
    {"note": "[NAME]", "other": "[MASKED", "third": "NAME_0123456789abcdef]"},
    {"count": 3, "flag": True, "rows": [None, 1.5, {"a": "b"}]},
]


@pytest.mark.parametrize("value", [*REFUSED, *DEEP])
def test_placeholders_are_found_at_any_depth(value):
    assert contains_placeholder(value) is True


@pytest.mark.parametrize("value", ACCEPTED)
def test_ordinary_values_are_not_placeholders(value):
    assert contains_placeholder(value) is False


@pytest.fixture
def in_app():
    user = get_user_model().objects.create_user(username="placeholder-owner")
    chat = AssistantChat.objects.create(owner=user)
    calls = []

    def handler(*args):
        calls.append(args[2])
        return "ok", []

    groups = [{"id": "g", "label": "Group", "members": [
        {"id": "m", "label": "Member", "available": True, "tools": ["lookup", "create"], "selectors": []}]}]
    registry = [hooks.ToolSpec("lookup", "Lookup", "Lookup", {}, handler, effect="read"),
                hooks.ToolSpec("create", "Create", "Create", {}, handler, effect="propose")]
    with override_settings(DCM_ASSISTANT_GROUP_CATALOGUE=lambda *_: groups, DCM_ASSISTANT_TOOL_REGISTRY=registry):
        group_grants.save_selection(chat, groups, ["g"], ["read", "propose"])
        yield user, chat, registry, calls


@pytest.mark.parametrize("arguments", [*REFUSED, *DEEP])
def test_in_app_propose_call_with_a_placeholder_is_refused_before_the_handler(in_app, arguments):
    user, chat, registry, calls = in_app
    with pytest.raises(DriverError) as error:
        async_to_sync(invoke_tool)(registry[1], user, chat, arguments, "cloud")
    assert error.value.code == PLACEHOLDER_REFUSED == "proposal_placeholder_refused"
    assert calls == []


@pytest.mark.parametrize("arguments", ACCEPTED)
def test_in_app_propose_call_with_ordinary_arguments_runs(in_app, arguments):
    user, chat, registry, calls = in_app
    assert async_to_sync(invoke_tool)(registry[1], user, chat, arguments, "cloud") == ("ok", [])
    assert calls == [arguments]


def test_in_app_read_call_may_carry_placeholder_text(in_app):
    user, chat, registry, calls = in_app
    arguments = {"query": TOKEN}
    assert async_to_sync(invoke_tool)(registry[0], user, chat, arguments, "cloud") == ("ok", [])
    assert calls == [arguments]


def _mcp_call(issued, name, arguments):
    return APIClient().post("/api/mcp/", {
        "jsonrpc": "2.0", "id": 7, "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }, format="json", secure=True, HTTP_AUTHORIZATION=f"Bearer {issued['token']}").json()["result"]


@pytest.fixture
def issued(mcp_setup):
    result, issued, _ = authorize_and_issue_token(
        mcp_setup["user"], group_ids=["records", "writes"], effects=["read", "propose"])
    assert result.status_code == 302
    return issued


@pytest.mark.parametrize("arguments", REFUSED)
def test_mcp_propose_call_with_a_placeholder_is_refused_with_the_stable_code(mcp_setup, issued, arguments):
    result = _mcp_call(issued, "write_record", arguments)

    assert result["isError"] is True
    assert result["structuredContent"] == {"error": "proposal_placeholder_refused"}
    assert result["content"] == [{"type": "text", "text": "proposal_placeholder_refused"}]
    assert mcp_setup["calls"] == []


def test_mcp_propose_call_with_ordinary_arguments_runs(mcp_setup, issued):
    result = _mcp_call(issued, "write_record", {"note": "ordinary text"})

    assert result["isError"] is False
    assert mcp_setup["calls"] == [("write_record",)]


def test_mcp_read_call_may_carry_placeholder_text(mcp_setup, issued):
    result = _mcp_call(issued, "read_record", {"query": "[MASKED]"})

    assert result["isError"] is False
    assert [call[0] for call in mcp_setup["calls"]] == ["read_record"]
