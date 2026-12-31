"""Decide whether a tool schema may be sent to OpenAI as a strict function schema.

The check only reads the schema. Everything it does not understand counts as not strict, which the API always accepts.
"""

_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}
_FORMATS = {"date-time", "time", "date", "duration", "email", "hostname", "ipv4", "ipv6", "uuid"}
_ANNOTATIONS = {"description", "title"}
_DEFINITIONS = ("$defs", "definitions")
_OBJECT_KEYS = {"properties", "required", "additionalProperties"}
_ARRAY_KEYS = {"items", "minItems", "maxItems"}
_KEYWORDS = {"type", "anyOf", "$ref", "enum", "const", "pattern", "format", "minLength", "maxLength", "minimum", "maximum",
             "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
             *_ANNOTATIONS, *_DEFINITIONS, *_OBJECT_KEYS, *_ARRAY_KEYS}


def is_strict_schema(schema):
    """True when the root is an object and every node, at every depth, can be expressed in strict mode."""
    return isinstance(schema, dict) and schema.get("type") == "object" and _conforms(schema, schema)


def _conforms(node, root):
    if not isinstance(node, dict) or set(node) - _KEYWORDS:
        return False
    for key in _DEFINITIONS:
        if key in node and not (isinstance(node[key], dict)
                                and all(_conforms(item, root) for item in node[key].values())):
            return False
    if "$ref" in node:
        return set(node) == {"$ref"} and _resolves(node["$ref"], root)
    if "anyOf" in node:
        branches = node["anyOf"]
        return (not set(node) - {"anyOf", *_ANNOTATIONS, *_DEFINITIONS}
                and isinstance(branches, list) and bool(branches)
                and all(_conforms(branch, root) for branch in branches))
    declared = node.get("type")
    types = declared if isinstance(declared, list) else [declared]
    if not types or not all(isinstance(item, str) and item in _TYPES for item in types):
        return False
    if "format" in node and not (isinstance(node["format"], str) and node["format"] in _FORMATS):
        return False
    if "object" in types:
        if not _closed_object(node, root):
            return False
    elif _OBJECT_KEYS & set(node):
        return False
    if "array" in types:
        return "items" in node and _conforms(node["items"], root)
    return not _ARRAY_KEYS & set(node)


def _closed_object(node, root):
    # Both keys have to be declared, also for an object without any field.
    properties, required = node.get("properties"), node.get("required")
    return (node.get("additionalProperties") is False
            and isinstance(properties, dict)
            and isinstance(required, list) and all(isinstance(name, str) for name in required)
            and len(required) == len(properties) and set(required) == set(properties)
            and all(_conforms(item, root) for item in properties.values()))


def _resolves(reference, root):
    if reference == "#":
        return True
    if not isinstance(reference, str):
        return False
    for key in _DEFINITIONS:
        prefix = f"#/{key}/"
        if reference.startswith(prefix):
            return reference[len(prefix):] in root.get(key, {})
    return False
