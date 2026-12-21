from copy import deepcopy

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from django_core_micha.assistant import group_grants, hooks
from django_core_micha.assistant.drivers.base import invoke_tool
from django_core_micha.assistant.group_grant_views import ChatGroupGrantsView
from django_core_micha.assistant.models import AssistantChat

pytestmark = pytest.mark.django_db


@pytest.fixture
def catalogue():
    return {"groups": [{"id": "g", "label": "Group", "object_scope": "s",
                         "members": [{"id": "m", "label": "Member", "available": True,
                                      "tools": ["tool"], "selectors": ["selector"]}]}],
            "object_scopes": [{"id": "s", "label": "Scope", "objects": [
                {"id": "a", "label": "A"}, {"id": "b", "label": "B"}]}]}


@pytest.fixture
def chat():
    user = get_user_model().objects.create_user(username="object-grants-owner")
    return AssistantChat.objects.create(owner=user)


def call(chat, method, data=None):
    request = getattr(APIRequestFactory(), method)("/", data, format="json")
    force_authenticate(request, chat.owner)
    return ChatGroupGrantsView.as_view()(request, chat_id=chat.pk)


def payload(revision, selection):
    return {"group_ids": ["g"], "grant_revision": str(revision),
            "catalogue_revision": "ignored", "object_selection": selection}


def test_catalogue_validation(catalogue):
    groups, scopes = group_grants.validate_catalogue_with_scopes(catalogue)
    assert groups[0]["object_scope"] == scopes[0]["id"]
    legacy = deepcopy(catalogue["groups"])
    del legacy[0]["object_scope"]
    assert "object_scope" not in group_grants.validate_catalogue(legacy)[0]
    cases = []
    bad = deepcopy(catalogue); bad["object_scopes"] *= 11; cases.append(bad)
    bad = deepcopy(catalogue); bad["object_scopes"][0]["objects"] = [{"id": str(i), "label": "x"} for i in range(501)]; cases.append(bad)
    bad = deepcopy(catalogue); bad["object_scopes"][0]["id"] = "invalid id"; cases.append(bad)
    bad = deepcopy(catalogue); bad["object_scopes"][0]["objects"][0]["id"] = "invalid id"; cases.append(bad)
    bad = deepcopy(catalogue); bad["groups"][0]["object_scope"] = "unknown"; cases.append(bad)
    bad = deepcopy(catalogue); bad["object_scopes"][0]["objects"].append(bad["object_scopes"][0]["objects"][0]); cases.append(bad)
    bad = deepcopy(catalogue); bad["groups"][0]["kind"] = "write"; cases.append(bad)
    bad = deepcopy(catalogue); bad["groups"][0]["members"][0]["confirmation"] = "direct"; cases.append(bad)
    for value in cases:
        with pytest.raises(ValueError, match="invalid_group_catalogue"):
            group_grants.validate_catalogue_with_scopes(value)


def test_round_trip_and_live_resolution(chat, catalogue):
    with override_settings(DCM_ASSISTANT_GROUP_CATALOGUE=lambda *_: catalogue):
        initial = call(chat, "get")
        assert initial.data["object_scopes"][0]["selection"] == []
        assert group_grants.allowed_objects(chat, chat.owner) == {"s": frozenset()}
        revision = initial.data["catalogue_revision"]
        for index, value in enumerate(("all", ["a"], [])):
            response = call(chat, "put", payload(index, {"s": value}))
            assert response.status_code == 200
            assert response.data["object_scopes"][0]["selection"] == value
            assert call(chat, "get").data["object_scopes"][0]["selection"] == value
        assert call(chat, "put", payload(3, {"s": ["unknown"]})).data["code"] == "invalid_selection"
        assert call(chat, "put", payload(0, {"s": ["unknown"]})).status_code == 409
        assert call(chat, "put", payload(3, {"s": ["a", "b"]})).status_code == 200
        catalogue["object_scopes"][0]["objects"].pop()
        assert group_grants.allowed_objects(chat, chat.owner) == {"s": frozenset({"a"})}
        assert call(chat, "get").data["catalogue_revision"] == revision
        assert call(chat, "put", payload(4, {"s": "all"})).status_code == 200
        catalogue["object_scopes"][0]["objects"].append({"id": "c", "label": "C"})
        assert group_grants.allowed_objects(chat, chat.owner) == {"s": frozenset({"a", "c"})}
        chat.refresh_from_db(); chat.object_grants = {"s": ["a", 1]}; chat.save(update_fields=["object_grants"])
        assert group_grants.allowed_objects(chat, chat.owner) == {"s": frozenset()}
        assert call(chat, "get").data["object_scopes"][0]["selection"] == []


def test_unscoped_projection_and_missing_selection(chat, catalogue):
    groups = deepcopy(catalogue["groups"])
    del groups[0]["object_scope"]
    with override_settings(DCM_ASSISTANT_GROUP_CATALOGUE=lambda *_: groups):
        assert "object_scopes" not in call(chat, "get").data
    with override_settings(DCM_ASSISTANT_GROUP_CATALOGUE=lambda *_: catalogue):
        assert call(chat, "put", payload(0, {"s": "all"})).status_code == 200
        data = payload(1, {}); del data["object_selection"]
        assert call(chat, "put", data).status_code == 200
        chat.refresh_from_db()
        assert chat.object_grants == {}
        assert call(chat, "get").data["object_scopes"][0]["selection"] == []
        assert group_grants.allowed_objects(chat, chat.owner) == {"s": frozenset()}


def test_context_and_tool_receive_objects(chat, catalogue):
    observed = []
    def context(chat, user, message, turn, *, allowed_selectors, allowed_objects):
        return allowed_objects
    def handler(user, chat, arguments, trust_class):
        observed.append(chat.allowed_objects)
        return "ok", []
    tool = hooks.ToolSpec("tool", "Tool", "Tool", {}, handler, effect="read")
    with override_settings(DCM_ASSISTANT_GROUP_CATALOGUE=lambda *_: catalogue,
                           DCM_ASSISTANT_TURN_CONTEXT=context, DCM_ASSISTANT_TOOL_REGISTRY=[tool]):
        assert call(chat, "put", payload(0, {"s": ["a"]})).status_code == 200
        assert hooks.build_turn_context(chat, chat.owner, "", None) == {"s": frozenset({"a"})}
        async_to_sync(invoke_tool)(tool, chat.owner, chat, {}, "trusted")
        assert observed == [{"s": frozenset({"a"})}]
        with override_settings(DCM_ASSISTANT_TURN_CONTEXT=lambda *args, allowed_selectors: "unsafe"):
            assert hooks.build_turn_context(chat, chat.owner, "", None) is None


def test_propose_tool_in_a_scoped_group_receives_the_chat_objects(chat, catalogue):
    observed = []
    def handler(user, chat, arguments, trust_class):
        observed.append(chat.allowed_objects)
        return "ok", []
    tool = hooks.ToolSpec("tool", "Tool", "Tool", {}, handler, effect="propose")
    with override_settings(DCM_ASSISTANT_GROUP_CATALOGUE=lambda *_: catalogue,
                           DCM_ASSISTANT_TOOL_REGISTRY=[tool]):
        saved = call(chat, "put", {**payload(0, {"s": ["a"]}), "effects": ["read", "propose"]})
        assert saved.status_code == 200
        async_to_sync(invoke_tool)(tool, chat.owner, chat, {}, "trusted")
        assert observed == [{"s": frozenset({"a"})}]
        assert chat.allowed_objects == {"s": frozenset({"a"})}


def test_catalogue_scope_boundaries_and_optional_key(catalogue):
    scopes = [{"id": f"s{i}", "label": "Scope", "objects": []} for i in range(10)]
    scopes[0]["id"] = "s"
    scopes[0]["objects"] = [{"id": str(i), "label": "Object"} for i in range(500)]
    value = {**catalogue, "object_scopes": scopes}
    assert len(group_grants.validate_catalogue_with_scopes(value)[1]) == 10
    assert len(group_grants.validate_catalogue_with_scopes(value)[1][0]["objects"]) == 500
    value = deepcopy(value)
    value["object_scopes"].append({"id": "extra", "label": "Scope", "objects": []})
    with pytest.raises(ValueError, match="invalid_group_catalogue"):
        group_grants.validate_catalogue_with_scopes(value)
    value = deepcopy(catalogue)
    value["object_scopes"].append(deepcopy(value["object_scopes"][0]))
    with pytest.raises(ValueError, match="invalid_group_catalogue"):
        group_grants.validate_catalogue_with_scopes(value)
    groups = deepcopy(catalogue["groups"])
    del groups[0]["object_scope"]
    assert group_grants.validate_catalogue_with_scopes({"groups": groups})[1] == []


@pytest.mark.parametrize("selection,revision,expected", [
    ({"s": ["unknown"]}, 0, 400),
    ({"unknown": ["a"]}, 0, 400),
    ({"s": ["a"]}, 99, 409),
    (None, 99, 409),
])
def test_rejected_selection_does_not_store(chat, catalogue, selection, revision, expected):
    data = payload(revision, selection)
    if selection is None:
        del data["object_selection"]
    with override_settings(DCM_ASSISTANT_GROUP_CATALOGUE=lambda *_: catalogue):
        response = call(chat, "put", data)
    assert response.status_code == expected
    if expected == 400:
        assert response.data["code"] == "invalid_selection"
    chat.refresh_from_db()
    assert chat.object_grants is None
    assert chat.group_grants is None
    assert chat.grant_revision == 0


@pytest.mark.parametrize("stored", ["invalid", [], {"s": 5}, {"s": [1]}, {"s": ["a", "a"]}])
def test_malformed_stored_grants_fail_closed(chat, catalogue, stored):
    expected = {"s": frozenset()}
    assert group_grants.effective_objects(stored, catalogue["object_scopes"]) == expected
    chat.group_grants = ["g"]
    chat.object_grants = stored
    chat.save(update_fields=["group_grants", "object_grants"])
    with override_settings(DCM_ASSISTANT_GROUP_CATALOGUE=lambda *_: catalogue):
        assert group_grants.allowed_objects(chat, chat.owner) == expected


@pytest.mark.parametrize("selection,expected", [("all", {"a", "b", "c"}), (["a", "b"], {"a", "b"})])
def test_catalogue_changes_respect_saved_selection(chat, catalogue, selection, expected):
    with override_settings(DCM_ASSISTANT_GROUP_CATALOGUE=lambda *_: catalogue):
        assert call(chat, "put", payload(0, {"s": selection})).status_code == 200
        catalogue["object_scopes"][0]["objects"].append({"id": "c", "label": "C"})
        assert group_grants.allowed_objects(chat, chat.owner) == {"s": frozenset(expected)}
        catalogue["object_scopes"][0]["objects"] = [o for o in catalogue["object_scopes"][0]["objects"] if o["id"] != "b"]
        assert group_grants.allowed_objects(chat, chat.owner) == {"s": frozenset(expected - {"b"})}
        chat.refresh_from_db()
        assert chat.object_grants == {"s": selection}


@pytest.mark.parametrize("inactive", ["disabled", "unavailable"])
def test_inactive_group_cannot_grant_scope(chat, catalogue, inactive):
    chat.group_grants = [] if inactive == "disabled" else ["g"]
    chat.object_grants = {"s": "all"}
    chat.save(update_fields=["group_grants", "object_grants"])
    if inactive == "unavailable":
        catalogue["groups"][0]["members"][0].update(available=False, unavailable_reason="Unavailable")
    with override_settings(DCM_ASSISTANT_GROUP_CATALOGUE=lambda *_: catalogue):
        assert group_grants.allowed_objects(chat, chat.owner) == {"s": frozenset()}
