# SPDX-License-Identifier: Apache-2.0
"""Small JSON Schema subset used to keep MCP tool contracts executable."""
from __future__ import annotations

from typing import Any

from .protocol import ToolError


def text(arguments: dict, key: str, required: bool = False, limit: int = 4000) -> str:
    value = arguments.get(key)
    if value is None or value == "":
        if required:
            raise ToolError(f"{key} is required.")
        return ""
    if not isinstance(value, (str, int, float)):
        raise ToolError(f"{key} must be text.")
    result = str(value).strip()
    if len(result) > limit:
        raise ToolError(f"{key} is too long (keep it under {limit} characters).")
    return result


def strings(arguments: dict, key: str) -> list[str]:
    value = arguments.get(key)
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ToolError(f"{key} must be a list of strings.")
    return [item.strip() for item in value if item.strip()]


def tidy(schema: dict, value: Any) -> Any:
    """``value`` with the harmless slips agents make put right, so only real mistakes are refused.

    An optional field sent as null (or an empty choice) counts as left out, a number stands for text, 20.0 for 20,
    "High" for the choice "high", and a bare string for an object whose only required field is text."""
    kinds = schema.get("type")
    kinds = kinds if isinstance(kinds, list) else [kinds]
    if isinstance(value, dict) and "object" in kinds:
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        extra = schema.get("additionalProperties")
        result = {}
        for key, item in value.items():
            child = properties.get(key)
            if child is None:
                child = extra if isinstance(extra, dict) else {}
            elif key not in required and (item is None or (item == "" and "enum" in child)):
                continue
            result[key] = tidy(child, item)
        return result
    if isinstance(value, list) and "array" in kinds:
        return [tidy(schema.get("items") or {}, item) for item in value]
    if isinstance(value, str) and "object" in kinds and "string" not in kinds:
        required = schema.get("required", [])
        if len(required) == 1 and schema["properties"][required[0]].get("type") == "string":
            return {required[0]: value}
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "string" in kinds and not {"number", "integer"} & set(kinds):
            value = str(value)
        elif "integer" in kinds and isinstance(value, float) and value.is_integer():
            return int(value)
    if isinstance(value, str) and "enum" in schema and value not in schema["enum"]:
        return next((choice for choice in schema["enum"] if isinstance(choice, str) and _plain(choice) == _plain(value)),
                    value)
    return value


def _plain(choice: str) -> str:
    return choice.strip().lower().replace("_", "-").replace(" ", "-")


def validate_object(schema: dict, value: Any, path: str = "arguments") -> str | None:
    """Return the first contract error for a tool argument object, or None when it matches its schema."""
    return _validate(schema, value, path)


def _validate(schema: dict, value: Any, path: str) -> str | None:
    expected = schema.get("type")
    valid_types = expected if isinstance(expected, list) else [expected]
    if expected is not None and not any(_matches_type(kind, value) for kind in valid_types):
        return f"{path} must be {_type_words(valid_types)}."

    if "enum" in schema and value not in schema["enum"]:
        return f"{path} is one of: {', '.join(map(str, schema['enum']))}."
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            return f"{path} must be at least {schema['minimum']}."
        if "maximum" in schema and value > schema["maximum"]:
            return f"{path} must be at most {schema['maximum']}."
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            return f"{path} needs at least {schema['minItems']} items."
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            return f"{path} allows at most {schema['maxItems']} items."
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value):
                error = _validate(item_schema, item, f"{path}[{index}]")
                if error:
                    return error
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                return f"{path}.{key} is required."
        for key, item in value.items():
            child = properties.get(key)
            if child is None:
                additional = schema.get("additionalProperties", True)
                if additional is False:
                    return f"{path}.{key} isn't an accepted field."
                if isinstance(additional, dict):
                    error = _validate(additional, item, f"{path}.{key}")
                    if error:
                        return error
            else:
                error = _validate(child, item, f"{path}.{key}")
                if error:
                    return error
    return None


def _matches_type(kind: str, value: Any) -> bool:
    return {
        "object": lambda: isinstance(value, dict),
        "array": lambda: isinstance(value, list),
        "string": lambda: isinstance(value, str),
        "boolean": lambda: isinstance(value, bool),
        "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
        "number": lambda: isinstance(value, (int, float)) and not isinstance(value, bool),
    }.get(kind, lambda: True)()


def _type_words(kinds: list[str | None]) -> str:
    return " or ".join(("an " if kind in ("object", "array", "integer") else "a ") + (kind or "value") for kind in kinds)
