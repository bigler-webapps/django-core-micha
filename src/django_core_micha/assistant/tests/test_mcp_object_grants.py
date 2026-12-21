"""MCP object consent and live action boundaries."""
import json

from asgiref.sync import async_to_sync
import pytest

from django_core_micha.assistant.hooks import ToolSpec
from django_core_micha.assistant.mcp_service import invoke_mcp_action
from django_core_micha.assistant.models import MCPConnection
from .mcp_test_support import catalogue, oauth_request

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def scoped(mcp_setup, settings):
    objects = [{"id": "one", "label": "One"}, {"id": "two", "label": "Two"}]
    seen = []

    def scoped_catalogue(chat, user):
        groups = catalogue(chat, user)
        groups[0]["object_scope"] = "records_scope"
        groups[1]["object_scope"] = "other_scope"
        return {"groups": groups, "object_scopes": [
            {"id": "records_scope", "label": "Records", "objects": list(objects)},
            {"id": "other_scope", "label": "Other", "objects": [{"id": "x", "label": "X"}]},
        ]}

    def handler(user, chat, arguments, trust_class):
        seen.append(chat.allowed_objects)
        return "ok", []

    settings.DCM_ASSISTANT_GROUP_CATALOGUE = scoped_catalogue
    settings.DCM_ASSISTANT_TOOL_REGISTRY = [
        ToolSpec("read_record", "Read Record", "Reads app records", {"type": "object"}, handler, effect="read"),
        ToolSpec("restricted_record", "Restricted Record", "Reads app records", {"type": "object"}, handler, effect="read"),
    ]
    return objects, seen


def approve(client, selection=None, *, form=False, groups=None, approved=True):
    data = {**oauth_request(), "project_id": "project-a", "group_ids": groups or ["records"],
            "approved": "true" if form and approved else "false" if form else approved}
    if selection is not None:
        data["object_selection"] = json.dumps(selection) if form else selection
    if form:
        return client.post("/api/mcp/authorize/", data,
                           content_type="application/x-www-form-urlencoded", secure=True)
    return client.post("/api/mcp/authorize/", data, format="json", secure=True)


def test_consent_projection_storage_and_list(scoped, signed_in_client):
    page = signed_in_client.get("/api/mcp/authorize/", oauth_request(project_id="project-a"), secure=True)
    assert page.status_code == 200
    selected_scope = page.json()["selected_scope"]
    assert {group["id"]: group["object_scope"] for group in selected_scope["groups"]
            if "object_scope" in group} == {
        "records": "records_scope", "restricted": "other_scope"}
    assert {group["object_scope"] for group in selected_scope["groups"] if "object_scope" in group} <= {
        scope["id"] for scope in selected_scope["object_scopes"]}
    assert page.json()["selected_scope"]["object_scopes"][0] == {
        "id": "records_scope", "label": "Records", "objects": scoped[0]}
    assert approve(signed_in_client, {"records_scope": ["one"]}).status_code == 302
    connection = MCPConnection.objects.get()
    assert connection.object_grants == {"records_scope": ["one"]}
    listing = signed_in_client.get("/api/mcp/connections/", secure=True)
    assert listing.json()["connections"][0]["object_selection"] == connection.object_grants
    assert approve(signed_in_client, {"records_scope": "all"}, form=True).status_code == 302
    assert MCPConnection.objects.filter(object_grants={"records_scope": "all"}).exists()


def test_live_resolution_and_catalogue_changes(scoped, signed_in_client, mcp_setup):
    objects, seen = scoped
    assert approve(signed_in_client, {"records_scope": ["one"]}).status_code == 302
    connection = MCPConnection.objects.get()
    call = lambda: async_to_sync(invoke_mcp_action)(connection.pk, mcp_setup["user"].pk, "read_record", {})
    call()
    assert seen[-1] == {"records_scope": frozenset({"one"}), "other_scope": frozenset()}
    objects[:] = [{"id": "two", "label": "Two"}, {"id": "three", "label": "Three"}]
    call()
    assert seen[-1]["records_scope"] == frozenset()
    connection.object_grants = {"records_scope": "all", "other_scope": "all"}
    connection.save(update_fields=["object_grants"])
    call()
    assert seen[-1] == {"records_scope": frozenset({"two", "three"}), "other_scope": frozenset()}
    objects.append({"id": "four", "label": "Four"})
    call()
    assert seen[-1]["records_scope"] == frozenset({"two", "three", "four"})
    connection.object_grants = {"records_scope": 42}
    connection.save(update_fields=["object_grants"])
    call()
    assert not seen[-1]["records_scope"]


def test_propose_tool_in_a_scoped_group_sees_the_object_grant(scoped, signed_in_client, mcp_setup, settings):
    _, seen = scoped
    registry = settings.DCM_ASSISTANT_TOOL_REGISTRY
    registry.append(ToolSpec("write_record", "Write Record", "Proposes app records",
                             {"type": "object"}, registry[0].handler, effect="propose"))
    scoped_catalogue = settings.DCM_ASSISTANT_GROUP_CATALOGUE

    def writes_scoped(chat, user):
        result = scoped_catalogue(chat, user)
        next(group for group in result["groups"] if group["id"] == "writes")["object_scope"] = "records_scope"
        return result

    settings.DCM_ASSISTANT_GROUP_CATALOGUE = writes_scoped
    response = signed_in_client.post("/api/mcp/authorize/", {
        **oauth_request(), "project_id": "project-a", "group_ids": ["writes"],
        "approved": True, "effects": ["propose"],
        "object_selection": {"records_scope": ["one"]},
    }, format="json", secure=True)
    assert response.status_code == 302
    connection = MCPConnection.objects.get()
    async_to_sync(invoke_mcp_action)(connection.pk, mcp_setup["user"].pk, "write_record", {})
    assert seen[-1] == {"records_scope": frozenset({"one"}), "other_scope": frozenset()}


@pytest.mark.parametrize("selection", [
    {"unknown": "all"}, {"records_scope": ["unknown"]}, {"records_scope": 1},
    [], "all",
])
def test_invalid_selection_rejected(scoped, signed_in_client, selection):
    assert approve(signed_in_client, selection).status_code == 400
    assert not MCPConnection.objects.exists()


def test_missing_selection_and_denial(scoped, signed_in_client):
    assert approve(signed_in_client, approved=False).status_code == 302
    assert not MCPConnection.objects.exists()
    assert approve(signed_in_client).status_code == 302
    assert MCPConnection.objects.get().object_grants == {"records_scope": []}


def test_no_scopes_preserves_consent_projection(mcp_setup, signed_in_client):
    page = signed_in_client.get("/api/mcp/authorize/", oauth_request(project_id="project-a"), secure=True)
    assert "object_scopes" not in page.json()["selected_scope"]
    assert all("object_scope" not in group for group in page.json()["selected_scope"]["groups"])
    assert approve(signed_in_client).status_code == 302
    assert MCPConnection.objects.get().object_grants == {}
    listing = signed_in_client.get("/api/mcp/connections/", secure=True)
    assert "object_selection" not in listing.json()["connections"][0]
    assert approve(signed_in_client, {"records_scope": "all"}).status_code == 400


def test_unavailable_group_scope_is_empty(scoped, signed_in_client, mcp_setup, settings):
    assert approve(signed_in_client, {"records_scope": "all", "other_scope": "all"},
                   groups=["records", "restricted"]).status_code == 302
    connection = MCPConnection.objects.get()
    original_catalogue = settings.DCM_ASSISTANT_GROUP_CATALOGUE

    def unavailable_catalogue(chat, user):
        result = original_catalogue(chat, user)
        result["groups"][1]["members"][0].update(available=False, unavailable_reason="Unavailable")
        return result

    settings.DCM_ASSISTANT_GROUP_CATALOGUE = unavailable_catalogue
    async_to_sync(invoke_mcp_action)(connection.pk, mcp_setup["user"].pk, "read_record", {})
    assert scoped[1][-1] == {"records_scope": frozenset({"one", "two"}), "other_scope": frozenset()}


def test_unchecked_group_scope_is_ignored(scoped, signed_in_client):
    response = approve(signed_in_client, {"records_scope": ["one"], "other_scope": "all"})
    assert response.status_code == 302
    assert MCPConnection.objects.get().object_grants == {"records_scope": ["one"]}
    assert approve(signed_in_client, {"unknown": "all"}).status_code == 400
