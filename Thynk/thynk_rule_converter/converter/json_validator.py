"""
Validate converted records against schemas/thynk_rule_schema.json.

A small built-in validator for the subset of JSON Schema the schema file
uses (type, enum, required, properties, items, minLength), so no extra
dependency is needed. The same schema is turned into the Gemini response
schema by model_response_schema().
"""

import copy
import json
import re

from config import SCHEMA_PATH

SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

# Filled by the converter code, never by the model.
SYSTEM_FIELDS = ("rule_id", "rule_name", "package_name", "region", "source", "conversion")

_TYPE_CHECKS = {
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "null": lambda v: v is None,
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
}


def _validate(value, schema, path, errors):
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} is not one of {schema['enum']}.")
        return

    types = schema.get("type")
    if types is not None:
        types = types if isinstance(types, list) else [types]
        if not any(_TYPE_CHECKS[t](value) for t in types):
            errors.append(f"{path}: expected {' or '.join(types)}.")
            return

    if isinstance(value, str) and "minLength" in schema:
        if len(value.strip()) < schema["minLength"]:
            errors.append(f"{path}: must not be empty.")

    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key}: missing.")
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                _validate(value[key], sub, f"{path}.{key}", errors)

    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            _validate(item, schema["items"], f"{path}[{i}]", errors)


def validate_rule(record, denial_categories=None):
    """Return a list of human-readable validation errors (empty = valid)."""
    if not isinstance(record, dict):
        return ["Rule output is not a JSON object."]

    errors = []
    _validate(record, SCHEMA, "record", errors)

    retrieval = record.get("retrieval")
    if denial_categories and isinstance(retrieval, dict):
        category = retrieval.get("denial_category")
        if category not in denial_categories:
            errors.append(
                f"record.retrieval.denial_category: {category!r} is not an allowed category."
            )
    if isinstance(retrieval, dict) and isinstance(retrieval.get("retrieval_text"), str):
        words = len(retrieval["retrieval_text"].split())
        if words < 40:
            errors.append(f"record.retrieval.retrieval_text: too short ({words} words).")

    return errors


def _normalise_code(code: str) -> str:
    return re.sub(r"[\s.]", "", code).upper()


def drop_ungrounded_codes(record, grounding_text: str):
    """
    Remove codes/IDs listed in retrieval.codes that do not appear in the DRL
    or its helper functions. Returns the list of removed values.
    """
    codes = (record.get("retrieval") or {}).get("codes")
    if not isinstance(codes, dict):
        return []

    haystack = _normalise_code(grounding_text)
    removed = []
    for key in ("activity_codes", "diagnosis_codes", "payer_ids"):
        values = codes.get(key)
        if not isinstance(values, list):
            continue
        kept = []
        for value in values:
            if isinstance(value, str) and _normalise_code(value) and _normalise_code(value) in haystack:
                kept.append(value)
            else:
                removed.append(f"{key}:{value}")
        codes[key] = kept
    return removed


def model_response_schema():
    """
    The record schema without system fields, wrapped as {"rules": [...]},
    in the JSON Schema subset Gemini structured output accepts.
    """
    record = copy.deepcopy(SCHEMA)
    for key in ("$schema", "title", "description"):
        record.pop(key, None)
    record["required"] = [k for k in record["required"] if k not in SYSTEM_FIELDS]
    for key in SYSTEM_FIELDS:
        record["properties"].pop(key, None)
    record["properties"]["extraction_quality"]["properties"].pop("validation_errors", None)

    def clean(node):
        if isinstance(node, dict):
            node.pop("minLength", None)
            node.pop("description", None)
            if "enum" in node and "type" not in node:
                node["type"] = "string"
            for value in node.values():
                clean(value)
        elif isinstance(node, list):
            for value in node:
                clean(value)

    clean(record)
    return {
        "type": "object",
        "required": ["rules"],
        "properties": {"rules": {"type": "array", "items": record}},
    }
