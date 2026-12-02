"""The generator is only useful if 'valid' values really are valid and 'invalid' ones really are invalid."""
import pytest

from apifuzz.checks import schema_errors
from apifuzz.generate import Generator, merge_all_of
from apifuzz.spec import load_spec, resolve
from conftest import SPEC

DEMO = resolve(load_spec(SPEC), load_spec(SPEC))["components"]["schemas"]
SYNTHETIC = {
    "formats": {"type": "object", "required": ["email", "when", "id"], "additionalProperties": False, "properties": {
        "email": {"type": "string", "format": "email"}, "when": {"type": "string", "format": "date-time"},
        "id": {"type": "string", "format": "uuid"}, "site": {"type": "string", "format": "uri"}}},
    "numbers": {"type": "object", "required": ["n", "x"], "properties": {
        "n": {"type": "integer", "exclusiveMinimum": 0, "maximum": 10}, "x": {"type": "number", "minimum": -1.5, "maximum": 1.5}}},
    "array": {"type": "array", "minItems": 2, "maxItems": 4, "items": {"type": "string", "minLength": 3, "maxLength": 5}},
    "nullable": {"type": "object", "required": ["note"], "properties": {"note": {"type": "string", "nullable": True, "maxLength": 10}}},
    "oneof": {"oneOf": [{"type": "integer", "minimum": 5}, {"type": "string", "enum": ["a", "b"]}]},
    "bool": {"type": "boolean"},
}
SCHEMAS = {**DEMO, **SYNTHETIC}


@pytest.mark.parametrize("name", sorted(SCHEMAS))
@pytest.mark.parametrize("seed", [0, 1, 7])
def test_every_valid_variant_satisfies_its_schema(name, seed):
    g = Generator(seed)
    for variant in range(12):
        value = g.value(SCHEMAS[name], variant)
        assert schema_errors(value, SCHEMAS[name]) == [], f"{name} variant {variant}: {value!r}"


@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_every_invalid_value_breaks_its_schema(name):
    schema = SCHEMAS[name]
    gen = Generator(0)
    cases = list(gen.invalid_bodies(schema)) if merge_all_of(schema).get("type") == "object" or "properties" in schema else list(gen.invalid_values(schema))
    assert cases, f"no invalid cases generated for {name}"
    for reason, bad in cases:
        if name == "nullable" and "null" in reason:
            continue
        assert schema_errors(bad, schema), f"{name}: '{reason}' produced a VALID value {bad!r}"


def test_invalid_bodies_cover_each_rule_of_the_demo_model():
    reasons = [r for r, _ in Generator(0).invalid_bodies(DEMO["NewBook"])]
    for expected in ["missing required field 'title'", "field 'year': below minimum 1450", "field 'year': above maximum 2100",
                     "field 'title': longer than maxLength 120", "field 'genre': value not in enum",
                     "field 'copies': decimal for an integer", "unknown field when additionalProperties is false", "body is not an object"]:
        assert expected in reasons


def test_valid_variants_include_boundaries_and_nasty_strings():
    g = Generator(0)
    years = {g.value(DEMO["NewBook"], v)["year"] for v in range(8)}
    assert {1450, 2100} <= years
    titles = [g.value(DEMO["NewBook"], v)["title"] for v in range(12)]
    assert any(not t.isascii() for t in titles), "a non-ASCII title is tried"
    assert any(len(t) == 120 for t in titles), "the longest allowed title is tried"


def test_same_seed_same_values():
    assert [Generator(3).value(DEMO["NewBook"], v) for v in range(6)] == [Generator(3).value(DEMO["NewBook"], v) for v in range(6)]
