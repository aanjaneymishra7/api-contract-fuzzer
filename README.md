# apifuzz: OpenAPI contract and fuzz tester

![CI](https://github.com/aanjaneymishra7/api-contract-fuzzer/actions/workflows/ci.yml/badge.svg)

`apifuzz` reads an OpenAPI 3 spec, generates hundreds of valid and deliberately invalid requests from the schemas, sends them to a running API, and reports every place where the API breaks its own contract. Each finding comes with a `curl` command that reproduces it.

It needs no hand-written test cases: the spec is the test plan.

```
$ apifuzz demo/openapi.yaml --base-url http://127.0.0.1:5051 --allow-delete
apifuzz: 4 operations, 52 requests, 7 errors, 2 warnings
  [ERROR] GET /books  server_error  (1 case)
      server error 500 for invalid input
      reproduce: curl -X GET 'http://127.0.0.1:5051/books?limit=0&genre=fiction'
  [ERROR] GET /books/{bookId}  schema_mismatch  (1 case)
      200 response does not match the documented schema: year: '1969' is not of type 'integer'
  [ERROR] POST /books  invalid_input_accepted  (1 case)
      invalid input was accepted with 201 (body: field 'copies': below minimum 0)
  [ERROR] POST /books  server_error  (1 case)
      server error 500 for valid input
      reproduce: curl -X POST http://127.0.0.1:5051/books ... -d '{"title": "नमस्ते दुनिया 🚀", ...}'
  ...
```

## What it checks

| Oracle | Severity | Fires when |
|---|---|---|
| `server_error` | error | any 5xx, for valid or invalid input |
| `invalid_input_accepted` | error | a request that breaks the schema gets a 2xx (an unknown field gets a warning only) |
| `schema_mismatch` | error | a response body does not match the documented schema (types, required fields, enums, ranges, formats) |
| `content_type` | error | a JSON response is documented but something else comes back |
| `undocumented_status` | warning | the status code is not in the spec's `responses` |
| `slow_response` | warning | the response takes longer than `--max-response-ms` |
| `no_response` | error | connection refused, timeout, etc. |

## How requests are generated

For every operation the generator builds:

- **Valid variants** (`--examples`, default 6): boundary values (min, max, exactly `maxLength`), every enum member, format-correct samples (email, uuid, date-time, uri), and "nasty" strings that are still valid, such as Devanagari, emoji, quotes and SQL-looking text. Valid input should never be rejected or crash the server.
- **Invalid variants**, each breaking exactly one rule: a missing required field, a value one below the minimum or one above the maximum, a string over `maxLength`, a value outside the enum, a decimal for an integer, a wrong type, a bad format, an unknown field when `additionalProperties: false`, and a body that is not an object. Path and query parameters get the same treatment.

Every invalid case is labelled with the rule it breaks, so a finding says exactly which validation is missing. A seed (`--seed`) makes runs reproducible.

The spec loader resolves local `$ref`s (including recursive ones), merges `allOf`, handles `oneOf`/`anyOf`, `nullable`, path-level parameters and `2XX`/`default` response keys.

## Usage

```bash
pip install -e ".[dev]"
apifuzz path/to/openapi.yaml --base-url https://staging.example.com \
    -H "Authorization: Bearer $TOKEN" \
    --path-value bookId=42 \
    --junit reports/apifuzz.xml --html reports/apifuzz.html --json reports/apifuzz.json
```

| Flag | Meaning |
|---|---|
| `--examples N` | valid variants per operation (default 6) |
| `--seed N` | random seed; the same seed sends the same requests |
| `--include ID` | only fuzz these operationIds (repeatable) |
| `--allow-delete` | DELETE operations are **skipped by default** so the tool is safe to point at shared environments |
| `--max-response-ms` | slow-response threshold (default 2000) |
| `--fail-on error\|warning\|never` | what makes the exit code non-zero |

Exit codes: `0` passed, `1` contract violations found, `2` the spec could not be loaded.

Reports: JUnit XML (one test case per endpoint, so CI shows which endpoint broke), a self-contained HTML report and JSON.

## The demo

`demo/library_api.py` is a small Flask API that matches `demo/openapi.yaml`. Started with `--buggy` it contains six planted bugs:

1. A non-ASCII book title crashes `POST /books` with a 500
2. Negative `copies` is accepted
3. `GET /books/{id}` returns `year` as a string
4. `GET /books?limit=0` divides by zero (500)
5. `DELETE` returns 200, but the spec documents 204
6. Unknown fields in the body are accepted

```bash
python -m demo.library_api --port 5050            # clean
python -m demo.library_api --port 5051 --buggy    # with bugs
apifuzz demo/openapi.yaml --base-url http://127.0.0.1:5050 --allow-delete   # 0 errors, 0 warnings
apifuzz demo/openapi.yaml --base-url http://127.0.0.1:5051 --allow-delete   # finds all 6
```

## How it is tested

- `tests/test_generate.py`: across several seeds, every "valid" value the generator makes passes its schema, and every "invalid" value fails it. This guards against the fuzzer itself raising false alarms.
- `tests/test_spec.py`: spec parsing, `$ref`, recursive refs, path-level parameters, response-key lookup.
- `tests/test_checks.py`: each oracle fires on its own and stays quiet on clean responses.
- `tests/test_end_to_end.py`: zero findings on the clean demo; every planted bug is found on the buggy one; exit codes; JUnit/HTML/JSON output; DELETE skipping; seed reproducibility.

The tests were themselves mutation-checked: 14 deliberate bugs were planted in the tool (for example "5xx not flagged", "no boundary values", "path-level parameters ignored"), and the suite caught all 14.

CI (`.github/workflows/ci.yml`) runs the tests on Python 3.10 and 3.12, then fuzzes both demo APIs. The build fails if the clean API produces a finding or if the buggy API passes, and the reports are uploaded as an artifact.

## Layout

```
apifuzz/
  spec.py       load the spec, resolve $refs, list operations
  generate.py   valid and invalid values from JSON Schema
  runner.py     build test cases, send them, record curl commands
  checks.py     the oracles
  report.py     console, JSON, JUnit, HTML
  cli.py        command line
demo/           Flask API + spec with planted bugs
tests/
```
