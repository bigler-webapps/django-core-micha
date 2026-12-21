import copy

import pytest

from django_core_micha.assistant.group_grants import (
    catalogue_revision, validate_catalogue, validate_catalogue_with_scopes)


def sample():
    return [{"id": "g", "label": "Group", "members": [
        {"id": "m", "label": "Member", "available": True, "tools": ["read"], "selectors": ["safe"]}]}]


def test_revision_ignores_labels_but_not_eligibility_or_tools():
    groups = sample()
    original = catalogue_revision(validate_catalogue(groups))
    groups[0]["label"] = "Planung"
    groups[0]["members"][0]["label"] = "Mitglied"
    assert catalogue_revision(validate_catalogue(groups)) == original
    groups[0]["members"][0]["available"] = False
    groups[0]["members"][0]["unavailable_reason"] = "Denied"
    assert catalogue_revision(validate_catalogue(groups)) != original
    changed = sample()
    changed[0]["members"][0]["tools"] = ["different"]
    assert catalogue_revision(validate_catalogue(changed)) != original


def test_revision_follows_the_declared_effect_of_a_listed_tool():
    groups = validate_catalogue(sample())
    assert (catalogue_revision(groups, {"read": "read"})
            != catalogue_revision(groups, {"read": "propose"}))
    assert catalogue_revision(groups, {"read": "read", "other": "propose"}) == catalogue_revision(groups, {"read": "read"})


def test_invalid_catalogues_are_rejected():
    duplicate_member = sample()
    duplicate_member[0]["members"].append(copy.copy(duplicate_member[0]["members"][0]))
    duplicate_group = sample() + sample()
    missing_reason = sample()
    missing_reason[0]["members"][0]["available"] = False
    for groups in (duplicate_member, duplicate_group, missing_reason, "not a list"):
        with pytest.raises(ValueError, match="invalid_group_catalogue"):
            validate_catalogue(groups)


@pytest.mark.parametrize("kind", ["read", "write", "other"])
def test_retired_group_kind_is_refused(kind):
    groups = sample()
    groups[0]["kind"] = kind
    with pytest.raises(ValueError, match="invalid_group_catalogue"):
        validate_catalogue(groups)


@pytest.mark.parametrize("confirmation", [None, "direct", "confirmation_required"])
def test_retired_member_confirmation_is_refused(confirmation):
    groups = sample()
    groups[0]["members"][0]["confirmation"] = confirmation
    with pytest.raises(ValueError, match="invalid_group_catalogue"):
        validate_catalogue(groups)


def test_object_scope_applies_to_any_group_and_projection_has_no_retired_fields():
    raw = {"groups": [{**sample()[0], "object_scope": "s"}],
           "object_scopes": [{"id": "s", "label": "Scope", "objects": [{"id": "o", "label": "Object"}]}]}
    groups, scopes = validate_catalogue_with_scopes(raw)
    assert groups[0]["object_scope"] == "s" and scopes[0]["id"] == "s"
    assert "kind" not in groups[0] and "confirmation" not in groups[0]["members"][0]
