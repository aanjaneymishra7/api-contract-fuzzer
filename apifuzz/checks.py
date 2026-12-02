"""Oracles: decide whether a response is a bug, and how serious it is."""
from __future__ import annotations

from dataclasses import dataclass

from jsonschema import Draft202012Validator, FormatChecker

from .generate import merge_all_of
from .runner import Result

ERROR, WARNING = "error", "warning"


@dataclass
class Finding:
    severity: str
    check: str
    operation: str
    case: str
    message: str
    curl: str
    status: int | None
    response: str


def _openapi_to_jsonschema(schema):
    """OpenAPI 3.0 -> JSON Schema: 'nullable: true' becomes a type list, and allOf parts are merged
    (OpenAPI uses allOf to combine models; plain JSON Schema would apply each part's
    additionalProperties: false separately and reject the combined object)."""
    if isinstance(schema, dict) and "allOf" in schema:
        schema = merge_all_of({**schema, "allOf": [_openapi_to_jsonschema(p) for p in schema["allOf"]]})
    if isinstance(schema, dict):
        out = {k: _openapi_to_jsonschema(v) for k, v in schema.items() if k not in ("nullable", "example", "xml", "readOnly", "writeOnly")}
        if schema.get("nullable") and "type" in schema:
            t = schema["type"]
            out["type"] = (t if isinstance(t, list) else [t]) + ["null"]
        return out
    if isinstance(schema, list):
        return [_openapi_to_jsonschema(v) for v in schema]
    return schema


def schema_errors(instance, schema) -> list[str]:
    v = Draft202012Validator(_openapi_to_jsonschema(schema), format_checker=FormatChecker())
    return [f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}" for e in sorted(v.iter_errors(instance), key=lambda e: list(e.absolute_path))][:5]


def check(result: Result, base: str, max_ms: float) -> list[Finding]:
    c, op = result.case, result.case.op
    snip = (result.text or "")[:300]

    def f(sev, name, msg):
        return Finding(sev, name, op.label, c.reason, msg, c.curl(base), result.status, snip)

    if result.error:
        return [f(ERROR, "no_response", f"request failed: {result.error}")]
    out: list[Finding] = []
    s = result.status
    if s >= 500:
        out.append(f(ERROR, "server_error", f"server error {s} for {c.kind} input"))
    if c.kind == "invalid" and 200 <= s < 300:
        sev = WARNING if "unknown field" in c.reason else ERROR
        out.append(f(sev, "invalid_input_accepted", f"invalid input was accepted with {s} ({c.reason})"))
    documented, schema = op.response_schema(s)
    if not documented and s < 500:
        out.append(f(WARNING, "undocumented_status", f"status {s} is not documented for {op.label} (documented: {', '.join(sorted(op.responses))})"))
    if documented and schema is not None:
        if not result.is_json:
            out.append(f(ERROR, "content_type", f"documented JSON response but got content-type '{result.content_type or 'none'}'"))
        else:
            errs = schema_errors(result.json, schema)
            if errs:
                out.append(f(ERROR, "schema_mismatch", f"{s} response does not match the documented schema: " + "; ".join(errs)))
    if result.elapsed_ms > max_ms:
        out.append(f(WARNING, "slow_response", f"took {result.elapsed_ms:.0f} ms (limit {max_ms:.0f} ms)"))
    return out
