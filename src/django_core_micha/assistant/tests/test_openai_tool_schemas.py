"""Which tools the OpenAI route sends as strict functions."""
import copy
from types import SimpleNamespace

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth import get_user_model

from django_core_micha.assistant.drivers.openai_api import OpenAIDriver
from django_core_micha.assistant.drivers.openai_strict import is_strict_schema
from django_core_micha.assistant.hooks import ToolSpec

from .release_support import model_row, release  # noqa: F401


def closed(properties, **extra):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False, **extra}


TEXT = {"type": "string"}
OPEN = {"type": "object", "properties": {"a": TEXT}, "required": ["a"]}
OPTIONAL = {"type": "object", "properties": {"a": TEXT, "b": TEXT}, "required": ["a"],
            "additionalProperties": False}

CONFORMING = [
    closed({}),
    closed({"a": TEXT, "nested": closed({"b": {"type": "integer"}})}),
    closed({"rows": {"type": "array", "items": closed({"a": TEXT})}}),
    closed({"maybe": {"anyOf": [closed({"a": TEXT}), {"type": "null"}]}}),
    closed({"maybe": closed({"a": TEXT}, type=["object", "null"])}),
    closed({"row": {"$ref": "#/$defs/row"}}, **{"$defs": {"row": closed({"a": TEXT})}}),
    # Bounds that strict mode accepts keep a closed schema strict.
    closed({"a": {"type": "string", "minLength": 1, "maxLength": 9},
            "b": {"type": ["array", "null"], "items": TEXT, "minItems": 2, "maxItems": 2},
            "c": {"type": ["integer", "null"], "enum": [10, 20, None], "minimum": 10, "maximum": 20}}),
    closed({"when": {"type": "string", "format": "date-time"}}),
]
NOT_CONFORMING = [
    {},
    {"type": "object"},
    OPEN,
    OPTIONAL,
    closed({"nested": OPTIONAL}),
    closed({"rows": {"type": "array", "items": OPTIONAL}}),
    closed({"maybe": {"anyOf": [OPEN, {"type": "null"}]}}),
    closed({"maybe": {**OPTIONAL, "type": ["object", "null"]}}),
    closed({"row": {"$ref": "#/$defs/row"}}, **{"$defs": {"row": OPTIONAL}}),
    closed({"row": {"$ref": "#/definitions/row"}}, definitions={"row": OPEN}),
    closed({"row": {"$ref": "#/$defs/missing"}}),
    closed({"rows": {"type": "array"}}),
    closed({"anything": {}}),
    closed({"a": {"oneOf": [TEXT]}}),
    closed({"link": {"type": "string", "format": "uri"}}),
    # The root has to be an object.
    TEXT,
    {"type": "array", "items": TEXT},
    # An object without fields still declares both keys, and no name twice.
    {"type": "object", "additionalProperties": False},
    {"type": "object", "properties": {}, "additionalProperties": False},
    {"type": "object", "required": [], "additionalProperties": False},
    closed({"a": TEXT}) | {"required": ["a", "a"]},
]


@pytest.mark.parametrize("schema", CONFORMING)
def test_conforming_schemas_are_strict(schema):
    assert is_strict_schema(schema) is True


@pytest.mark.parametrize("schema", NOT_CONFORMING)
def test_other_schemas_are_not_strict(schema):
    assert is_strict_schema(schema) is False


@pytest.mark.django_db(transaction=True)
def test_one_request_decides_per_tool_and_keeps_the_declared_schemas(release):
    release(models=[model_row("fast", family="openai", tier="standard", efforts=["low"], default_effort="low")],
            default="fast")
    user = get_user_model().objects.create_user(username="schema-user")
    requests = []

    class Responses:
        async def create(self, **kwargs):
            requests.append(copy.deepcopy(kwargs))

            async def stream():
                yield SimpleNamespace(type="response.completed", response=SimpleNamespace(
                    usage=SimpleNamespace(input_tokens=1, output_tokens=1), output=[]))
            return stream()

    schemas = {"strict_tool": closed({"a": TEXT}), "optional_tool": copy.deepcopy(OPTIONAL)}
    declared = copy.deepcopy(schemas)
    tools = [ToolSpec(name, name, name, schema, lambda *args: ("", []), effect="read")
             for name, schema in schemas.items()]
    driver = OpenAIDriver(SimpleNamespace(responses=Responses()))

    async def run():
        async for _ in driver.stream(model="fast", messages=[{"role": "user", "content": "hi"}],
                                     tools=tools, user=user, effort="low"):
            pass
    async_to_sync(run)()

    sent = {row["name"]: row for row in requests[0]["tools"]}
    assert {name: row["strict"] for name, row in sent.items()} == {"strict_tool": True, "optional_tool": False}
    assert {name: row["parameters"] for name, row in sent.items()} == declared
    assert schemas == declared
