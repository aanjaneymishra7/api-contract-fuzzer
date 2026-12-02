"""Generate valid values from JSON Schemas, and invalid mutations of them.

Valid values come from examples, enums, boundaries and "nasty but legal" strings
(unicode, quotes, markup) that often crash servers. Invalid mutations each carry a
reason, so a report can say exactly which rule the API failed to enforce.
"""
from __future__ import annotations

import copy
import random
import string
from dataclasses import dataclass
from typing import Any, Iterator

NASTY_STRINGS = [
    "नमस्ते दुनिया 🚀",                 # non-ASCII + emoji
    "O'Brien \"quoted\"",
    "<script>alert(1)</script>",
    "' OR '1'='1",
    "   leading and trailing   ",
    "‮RTL override",
    "a\\b/c%20d",
]
FORMAT_SAMPLES = {
    "email": "user.test+qa@example.com",
    "date": "2026-01-31",
    "date-time": "2026-01-31T10:20:30Z",
    "uuid": "123e4567-e89b-42d3-a456-426614174000",
    "uri": "https://example.com/path?q=1",
}
BAD_FORMAT = {"email": "not-an-email", "date": "2026-13-45", "date-time": "yesterday", "uuid": "not-a-uuid", "uri": "::no scheme::"}


def _type(schema: dict) -> str:
    t = schema.get("type")
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), "string")
    if t:
        return t
    if "properties" in schema:
        return "object"
    if "items" in schema:
        return "array"
    return "string"


def merge_all_of(schema: dict) -> dict:
    if "allOf" not in schema:
        return schema
    out: dict = {k: v for k, v in schema.items() if k != "allOf"}
    for part in schema["allOf"]:
        part = merge_all_of(part)
        out.setdefault("properties", {}).update(part.get("properties", {}))
        out["required"] = sorted(set(out.get("required", [])) | set(part.get("required", [])))
        for k, v in part.items():
            if k not in ("properties", "required"):
                out.setdefault(k, v)
    return out


class Generator:
    def __init__(self, seed: int = 0):
        self.rng = random.Random(seed)

    # ---------- valid values ----------
    def value(self, schema: dict, variant: int = 0) -> Any:
        """A valid value. variant 0 = the plainest valid value; higher variants explore boundaries and nasty strings."""
        schema = merge_all_of(schema or {})
        for key in ("oneOf", "anyOf"):
            if key in schema:
                return self.value(schema[key][variant % len(schema[key])], variant)
        if "const" in schema:
            return schema["const"]
        if "enum" in schema:
            return schema["enum"][variant % len(schema["enum"])]
        if variant == 0 and "example" in schema:
            return schema["example"]
        if variant == 0 and "default" in schema:
            return schema["default"]
        t = _type(schema)
        if t == "string":
            return self._string(schema, variant)
        if t == "integer":
            return self._number(schema, variant, integer=True)
        if t == "number":
            return self._number(schema, variant, integer=False)
        if t == "boolean":
            return variant % 2 == 0
        if t == "array":
            lo, hi = schema.get("minItems", 0), schema.get("maxItems", max(schema.get("minItems", 0), 3))
            n = [max(lo, 1) if hi >= 1 else 0, lo, hi][variant % 3]
            return [self.value(schema.get("items", {}), variant + i) for i in range(n)]
        if t == "object":
            props, required = schema.get("properties", {}), set(schema.get("required", []))
            # variant 0: every property; odd variants: required properties only
            keys = [k for k in props if variant % 2 == 0 or k in required]
            return {k: self.value(props[k], variant) for k in keys}
        return None

    def _string(self, s: dict, variant: int) -> str:
        lo, hi = s.get("minLength", 0), s.get("maxLength")
        if s.get("format") in FORMAT_SAMPLES:
            return FORMAT_SAMPLES[s["format"]]
        if "pattern" in s:
            return s.get("example", "")          # we don't generate from arbitrary regexes; use the example
        if variant == 0:
            base = "test value"
        elif variant % 4 == 1:
            base = NASTY_STRINGS[(variant // 4) % len(NASTY_STRINGS)]
        elif variant % 4 == 2 and hi is not None:
            base = "x" * hi                      # longest allowed
        else:
            base = "".join(self.rng.choice(string.ascii_letters) for _ in range(self.rng.randint(1, 20)))
        if len(base) < lo:
            base += "y" * (lo - len(base))
        if hi is not None:
            base = base[:hi]
        return base

    def _number(self, s: dict, variant: int, integer: bool):
        lo = s.get("minimum"); hi = s.get("maximum")
        if s.get("exclusiveMinimum") is not None and not isinstance(s.get("exclusiveMinimum"), bool):
            lo = s["exclusiveMinimum"] + (1 if integer else 0.001)
        if s.get("exclusiveMaximum") is not None and not isinstance(s.get("exclusiveMaximum"), bool):
            hi = s["exclusiveMaximum"] - (1 if integer else 0.001)
        lo = 0 if lo is None else lo
        hi = lo + 100 if hi is None else hi
        choice = [lo if variant else (lo + hi) / 2, lo, hi, self.rng.uniform(lo, hi)][variant % 4]
        return int(choice) if integer else round(float(choice), 3)

    # ---------- invalid mutations ----------
    def invalid_values(self, schema: dict) -> Iterator[tuple[str, Any]]:
        """Values that break exactly one rule of a (scalar) schema, with the rule broken."""
        schema = merge_all_of(schema or {})
        if "oneOf" in schema or "anyOf" in schema:
            # only values that no alternative accepts are truly invalid
            from jsonschema import Draft202012Validator
            branches = [Draft202012Validator(b) for b in schema.get("oneOf", schema.get("anyOf", []))]
            for reason, bad in [("null value", None), ("wrong type (object)", {}), ("wrong type (array)", []),
                                ("wrong type (boolean)", True), ("value matching no alternative", "__matches_nothing__"), ("value matching no alternative", -987654)]:
                if not any(v.is_valid(bad) for v in branches):
                    yield reason, bad
            return
        t = _type(schema)
        nullable = schema.get("nullable") or (isinstance(schema.get("type"), list) and "null" in schema["type"])
        if not nullable:
            yield "null value", None
        if t in ("integer", "number"):
            yield "wrong type (string instead of number)", "abc"
            if "minimum" in schema:
                yield f"below minimum {schema['minimum']}", schema["minimum"] - 1
            if "maximum" in schema:
                yield f"above maximum {schema['maximum']}", schema["maximum"] + 1
            if t == "integer":
                yield "decimal for an integer", 1.5
        elif t == "string":
            yield "wrong type (number instead of string)", 12345
            if "enum" in schema:
                yield "value not in enum", "__not_in_enum__"
            if schema.get("minLength", 0) > 0:
                yield f"shorter than minLength {schema['minLength']}", "x" * (schema["minLength"] - 1)
            if "maxLength" in schema:
                yield f"longer than maxLength {schema['maxLength']}", "x" * (schema["maxLength"] + 1)
            if schema.get("format") in BAD_FORMAT:
                yield f"invalid {schema['format']}", BAD_FORMAT[schema["format"]]
        elif t == "boolean":
            yield "wrong type (string instead of boolean)", "yes"
        elif t == "array":
            yield "wrong type (object instead of array)", {}
            if schema.get("minItems", 0) > 0:
                yield f"fewer than minItems {schema['minItems']}", []
        elif t == "object":
            yield "wrong type (array instead of object)", []

    def invalid_bodies(self, schema: dict) -> Iterator[tuple[str, Any]]:
        """Request bodies that each break one rule: missing required field, bad field, extra field, wrong shape."""
        schema = merge_all_of(schema or {})
        if _type(schema) != "object":
            yield from self.invalid_values(schema)
            return
        valid = self.value(schema, 0)
        yield "body is not an object", ["not", "an", "object"]
        for req in schema.get("required", []):
            b = copy.deepcopy(valid); b.pop(req, None)
            yield f"missing required field '{req}'", b
        for name, prop in schema.get("properties", {}).items():
            if _type(merge_all_of(prop)) == "object":
                continue
            for reason, bad in self.invalid_values(prop):
                b = copy.deepcopy(valid); b[name] = bad
                yield f"field '{name}': {reason}", b
        if schema.get("additionalProperties") is False:
            b = copy.deepcopy(valid); b["__unexpected_field__"] = "x"
            yield "unknown field when additionalProperties is false", b
