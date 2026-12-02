from apifuzz.checks import ERROR, WARNING, check
from apifuzz.runner import Case, Result
from apifuzz.spec import Operation

OP = Operation("post", "/items/{id}", "op", responses={
    "201": {"type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}}}, "400": None, "404": None})


def run(status, kind="valid", json=None, ctype="application/json", ms=10, reason="valid input", error=None):
    case = Case(OP, kind, reason, {"id": 5}, {"q": "a b"}, {}, {"name": "x"}, True)
    r = Result(case, status, ms, ctype, json, json is not None, "body", error)
    return {(f.severity, f.check) for f in check(r, "http://api", 2000)}


def test_clean_responses_produce_nothing():
    assert run(201, json={"id": 1}) == set()
    assert run(400, kind="invalid", ctype="text/plain") == set()
    assert run(404) == set()


def test_each_oracle():
    assert (ERROR, "server_error") in run(500, ctype="text/html")
    assert run(201, kind="invalid", json={"id": 1}, reason="field 'a': below minimum 1") == {(ERROR, "invalid_input_accepted")}
    assert run(201, kind="invalid", json={"id": 1}, reason="body: unknown field when additionalProperties is false") == {(WARNING, "invalid_input_accepted")}
    assert run(418) == {(WARNING, "undocumented_status")}
    assert run(201, json={"id": "1"}) == {(ERROR, "schema_mismatch")}
    assert run(201, ctype="text/html") == {(ERROR, "content_type")}
    assert run(201, json={"id": 1}, ms=2500) == {(WARNING, "slow_response")}
    assert run(None, error="ConnectionError: refused") == {(ERROR, "no_response")}


def test_findings_carry_a_reproducible_curl_command():
    case = Case(OP, "valid", "valid input", {"id": "a/b"}, {"q": "x y"}, {"X-Token": "t"}, {"name": "नमस्ते"}, True)
    curl = case.curl("http://api/")
    assert curl.startswith("curl -X POST 'http://api/items/a%2Fb?q=x+y'")
    assert "-H 'X-Token: t'" in curl and "नमस्ते" in curl
