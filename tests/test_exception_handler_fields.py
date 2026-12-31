"""Field errors are reported at their field, whatever the field is called."""
import pytest
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from django_core_micha.auth.exception_handler import custom_exception_handler

NAMES = ("code", "message", "params", "i18nKey")


def _errors(detail):
    return custom_exception_handler(ValidationError(detail), {}).data["errors"]


def _refused(serializer_class, data):
    serializer = serializer_class(data=data)
    assert not serializer.is_valid()
    return _errors(serializer.errors)


def _required(field):
    return {"field": field, "code": "required", "message": "This field is required."}


def _form(*names, **nested):
    fields = {name: serializers.CharField() for name in names}
    return type("Form", (serializers.Serializer,), {**fields, **nested})


@pytest.mark.parametrize("name", NAMES)
def test_a_field_is_reported_alone_and_next_to_others(name):
    assert _refused(_form(name), {}) == [_required(name)]
    assert _refused(_form("title", name), {}) == [_required("title"), _required(name)]


@pytest.mark.parametrize("name", NAMES)
def test_a_field_is_reported_in_sub_forms_and_lists(name):
    child = _form(name)
    outer = _form(sub=child(), rows=child(many=True))

    assert _refused(outer, {"sub": {}, "rows": [{}]}) == [
        _required(f"sub.{name}"), _required(f"rows.0.{name}"),
    ]


@pytest.mark.parametrize("name", NAMES)
def test_a_sub_form_of_that_name_is_reported_with_its_path(name):
    outer = _form("title", **{name: _form("width", "code")()})

    # The sub-form is declared first: it is created before the field "title".
    assert _refused(outer, {name: {}}) == [
        _required(f"{name}.width"), _required(f"{name}.code"), _required("title"),
    ]


@pytest.mark.parametrize("params", [None, {}, {"max": 3}, {"ids": [1, 2], "by": {"name": ["x"]}}])
def test_a_finished_error_object_stays_one(params):
    detail = {"code": "Shop.FULL", "message": "Full", "i18nKey": "shop.full"}
    if params is not None:
        detail["params"] = params

    errors = _errors({"amount": detail})

    assert len(errors) == 1
    assert {key: errors[0][key] for key in ("field", "code", "message", "i18nKey")} == {
        "field": "amount", "code": "Shop.FULL", "message": "Full", "i18nKey": "shop.full",
    }
    assert ("params" in errors[0]) is (params is not None)
    assert _as_text(errors[0].get("params", {})) == _as_text(params or {})


def _as_text(value):
    """The REST framework turns every plain value of an error into a string."""
    if isinstance(value, dict):
        return {key: _as_text(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_as_text(item) for item in value]
    return str(value)


def test_params_alone():
    # A sub-form called "params" with no other refused field.
    outer = _form(params=_form("width", "code")())
    assert _refused(outer, {"params": {}}) == [_required("params.width"), _required("params.code")]
    # An error object that carries nothing but params.
    assert _errors({"params": {"max": 3}}) == [{"field": None, "code": "error", "params": {"max": "3"}}]


def test_a_list_beside_a_plain_code_is_not_swallowed():
    assert _errors({"code": "Shop.FULL", "title": ["Required."]}) == [
        {"field": "code", "code": "invalid", "message": "Shop.FULL"},
        {"field": "title", "code": "invalid", "message": "Required."},
    ]


def test_errors_without_a_field():
    assert _errors("Not possible") == [{"field": None, "code": "invalid", "message": "Not possible"}]
    assert [error["message"] for error in _errors(["One", "Two"])] == ["One", "Two"]
    assert _errors({"code": "Shop.FULL"}) == [{"field": None, "code": "Shop.FULL"}]
    assert _errors([{"code": "Shop.FULL"}]) == [{"field": None, "code": "Shop.FULL"}]
