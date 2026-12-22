"""Effects of a chat grant: the in-app offer, the authorization re-check and the grants API."""
import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.assistant import group_grants, hooks
from django_core_micha.assistant.drivers.base import DriverError, invoke_tool
from django_core_micha.assistant.group_grant_views import ChatGroupGrantsView
from django_core_micha.assistant.models import AssistantChat

pytestmark = pytest.mark.django_db(transaction=True)


def _tool(name, effect, calls=None):
    def handler(*_):
        if calls is not None:
            calls.append(name)
        return "ok", []
    return hooks.ToolSpec(name, name, name, {}, handler, effect=effect)


@pytest.fixture
def setup():
    user = get_user_model().objects.create_user(username="effects-owner")
    chat = AssistantChat.objects.create(owner=user)
    groups = [{"id": "g", "label": "Group", "members": [
        {"id": "m-read", "label": "Read", "available": True, "tools": ["lookup"], "selectors": []},
        {"id": "m-propose", "label": "Propose", "available": True, "tools": ["create"], "selectors": []},
    ]}]
    registry = [_tool("lookup", "read"), _tool("create", "propose"), _tool("extra", "read")]
    with override_settings(DCM_ASSISTANT_GROUP_CATALOGUE=lambda *_: groups, DCM_ASSISTANT_TOOL_REGISTRY=registry):
        yield user, chat, groups, registry


def call(chat, method, data=None):
    request = getattr(APIRequestFactory(), method)("/", data, format="json")
    force_authenticate(request, chat.owner)
    return ChatGroupGrantsView.as_view()(request, chat_id=chat.pk)


def payload(chat, **overrides):
    data = {"group_ids": ["g"], "grant_revision": str(AssistantChat.objects.get(pk=chat.pk).grant_revision),
            "catalogue_revision": "ignored"}
    data.update(overrides)
    return data


@pytest.mark.parametrize("effects,offered", [
    (["read"], {"lookup"}),
    (["read", "propose"], {"lookup", "create"}),
    (["propose"], {"create"}),
])
def test_effects_gate_the_offer_and_the_authorization_recheck(setup, effects, offered):
    user, chat, groups, _ = setup
    group_grants.save_selection(chat, groups, ["g"], effects)

    assert {tool.name for tool in hooks.tools_for_chat(chat)} == offered
    for name in ("lookup", "create"):
        assert group_grants.tool_authorization(chat.pk, user, name)[0] is (name in offered)


def test_existing_and_unsaved_chats_hold_read_only(setup):
    user, chat, _, _ = setup
    assert chat.effect_grants == ["read"] and chat.group_grants is None
    assert {tool.name for tool in hooks.tools_for_chat(chat)} == {"lookup"}
    assert group_grants.tool_authorization(chat.pk, user, "create")[0] is False


def test_unreadable_stored_effects_fall_back_to_read(setup):
    user, chat, _, _ = setup
    for stored in ([], "propose", ["write"], ["propose", "propose"]):
        AssistantChat.objects.filter(pk=chat.pk).update(effect_grants=stored)
        assert group_grants.tool_authorization(chat.pk, user, "create")[0] is False
        assert group_grants.tool_authorization(chat.pk, user, "lookup")[0] is True


def test_invoke_tool_refuses_a_propose_tool_under_a_read_grant(setup):
    user, chat, _, registry = setup
    propose = registry[1]
    with pytest.raises(DriverError, match="access_lost"):
        async_to_sync(invoke_tool)(propose, user, chat, {}, "cloud")


def test_invoke_tool_refuses_a_propose_tool_without_any_grant_context(setup):
    user, chat, _, registry = setup
    with override_settings(DCM_ASSISTANT_GROUP_CATALOGUE=None):
        with pytest.raises(DriverError, match="access_lost"):
            async_to_sync(invoke_tool)(registry[1], user, chat, {}, "cloud")
        assert async_to_sync(invoke_tool)(registry[0], user, chat, {}, "cloud") == ("ok", [])


def test_a_chat_in_a_former_shared_scope_follows_the_ordinary_grant(setup):
    user, chat, groups, registry = setup
    chat.scope = "shared"
    chat.save(update_fields=["scope"])
    with override_settings(DCM_ASSISTANT_SCOPE_PERMISSION=lambda *_: True):
        # The default grant holds `read` only, so the propose tool is neither offered nor allowed.
        assert {tool.name for tool in hooks.tools_for_chat(chat)} == {"lookup"}
        assert group_grants.tool_authorization(chat.pk, user, "create")[0] is False
        assert group_grants.tool_authorization(chat.pk, user, "lookup")[0] is True


def test_effects_round_trip_through_the_grants_api(setup):
    _, chat, _, _ = setup
    first = call(chat, "get").data
    assert first["effects"] == ["read"] and first["offers_proposals"] is True

    saved = call(chat, "put", payload(chat, effects=["propose", "read"]))
    assert saved.status_code == 200
    assert saved.data["effects"] == ["read", "propose"]
    assert call(chat, "get").data["effects"] == ["read", "propose"]
    assert AssistantChat.objects.get(pk=chat.pk).effect_grants == ["read", "propose"]

    assert call(chat, "put", payload(chat, effects=["propose"])).data["effects"] == ["propose"]
    # A save that omits the field never widens the grant.
    assert call(chat, "put", payload(chat)).data["effects"] == ["read"]
    assert AssistantChat.objects.get(pk=chat.pk).effect_grants == ["read"]


@pytest.mark.parametrize("bad", [[], None, "propose", ["write"], ["read", "read"], [1], ["read", "propose", "x"]])
def test_invalid_effects_are_refused_and_not_stored(setup, bad):
    _, chat, _, _ = setup
    response = call(chat, "put", payload(chat, effects=bad))
    assert response.status_code == 400 and response.data["code"] == "invalid_request"
    stored = AssistantChat.objects.get(pk=chat.pk)
    assert stored.effect_grants == ["read"] and stored.grant_revision == 0


def test_reauthorize_group_ids_is_an_unknown_field(setup):
    _, chat, _, _ = setup
    response = call(chat, "put", payload(chat, reauthorize_group_ids=["g"]))
    assert response.status_code == 400 and response.data["code"] == "invalid_request"
    assert AssistantChat.objects.get(pk=chat.pk).grant_revision == 0


def test_offer_flag_is_false_without_a_listed_propose_tool(setup):
    _, chat, groups, _ = setup
    with override_settings(DCM_ASSISTANT_TOOL_REGISTRY=[_tool("lookup", "read"), _tool("create", "read")]):
        assert call(chat, "get").data["offers_proposals"] is False
    groups[0]["members"][1]["available"] = False
    groups[0]["members"][1]["unavailable_reason"] = "No access"
    assert call(chat, "get").data["offers_proposals"] is False


def test_member_added_to_a_granted_group_is_effective_without_resaving(setup):
    user, chat, groups, _ = setup
    assert call(chat, "put", payload(chat)).status_code == 200
    assert {tool.name for tool in hooks.tools_for_chat(chat)} == {"lookup"}

    groups[0]["members"].append({"id": "m-extra", "label": "Extra", "available": True,
                                 "tools": ["extra"], "selectors": []})
    assert {tool.name for tool in hooks.tools_for_chat(chat)} == {"lookup", "extra"}
    assert group_grants.tool_authorization(chat.pk, user, "extra")[0] is True
    members = {m["id"]: m for m in call(chat, "get").data["groups"][0]["members"]}
    assert members["m-extra"]["effective"] is True


def test_a_tools_effect_is_part_of_the_catalogue_revision(setup):
    _, chat, _, _ = setup
    revision = call(chat, "get").data["catalogue_revision"]
    assert call(chat, "get").data["catalogue_revision"] == revision
    with override_settings(DCM_ASSISTANT_TOOL_REGISTRY=[_tool("lookup", "read"), _tool("create", "read"),
                                                          _tool("extra", "read")]):
        assert call(chat, "get").data["catalogue_revision"] != revision
