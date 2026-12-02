import pytest

from apifuzz.spec import load_spec, operations, resolve
from conftest import SPEC


def test_operations_params_bodies_and_responses_are_read():
    ops = {o.label: o for o in operations(load_spec(SPEC))}
    assert set(ops) == {"GET /books", "POST /books", "GET /books/{bookId}", "DELETE /books/{bookId}"}
    get_one = ops["GET /books/{bookId}"]
    assert [(p.name, p.location, p.required, p.example) for p in get_one.params] == [("bookId", "path", True, 1)], "path-level params shared"
    post = ops["POST /books"]
    assert post.body_required and post.body_schema["required"] == ["title", "author", "year", "genre"]
    assert post.body_schema["properties"]["genre"]["enum"] == ["fiction", "science", "history"], "$ref resolved"
    assert ops["DELETE /books/{bookId}"].responses["204"] is None


def test_response_lookup_supports_ranges_and_default():
    from apifuzz.spec import Operation
    op = Operation("get", "/x", "x", responses={"200": {"type": "object"}, "4XX": {"type": "string"}, "DEFAULT": None})
    op.responses["default"] = op.responses.pop("DEFAULT")
    assert op.response_schema(200) == (True, {"type": "object"})
    assert op.response_schema(404) == (True, {"type": "string"})
    assert op.response_schema(503) == (True, None)
    assert Operation("get", "/y", "y", responses={"200": None}).response_schema(500) == (False, None)


def test_recursive_refs_do_not_loop():
    doc = {"openapi": "3.0.0", "components": {"schemas": {"Node": {"type": "object", "properties": {"child": {"$ref": "#/components/schemas/Node"}}}}}}
    node = resolve({"$ref": "#/components/schemas/Node"}, doc)
    assert node["type"] == "object" and node["properties"]["child"] == {}, "the recursive branch is cut, not expanded forever"


def test_non_openapi_and_remote_refs_are_rejected(tmp_path):
    p = tmp_path / "x.yaml"; p.write_text("swagger: '2.0'\n")
    with pytest.raises(ValueError):
        load_spec(p)
    with pytest.raises(ValueError):
        resolve({"$ref": "https://example.com/schema.json"}, {})
