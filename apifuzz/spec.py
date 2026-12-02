"""Load an OpenAPI 3 document, resolve $refs, and list its operations."""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

METHODS = ("get", "post", "put", "patch", "delete")


def load_spec(path: str | Path) -> dict:
    text = Path(path).read_text(encoding="utf-8")
    doc = json.loads(text) if str(path).endswith(".json") else yaml.safe_load(text)
    if not isinstance(doc, dict) or not str(doc.get("openapi", "")).startswith("3."):
        raise ValueError(f"{path} is not an OpenAPI 3 document")
    return doc


def resolve(node: Any, root: dict, _seen: tuple = ()) -> Any:
    """Inline every local $ref (#/components/...). Recursive references stop after one level."""
    if isinstance(node, dict):
        if "$ref" in node:
            ref = node["$ref"]
            if not ref.startswith("#/"):
                raise ValueError(f"only local $refs are supported, got {ref}")
            if ref in _seen:
                return {}
            target = root
            for part in ref[2:].split("/"):
                target = target[part.replace("~1", "/").replace("~0", "~")]
            return resolve(copy.deepcopy(target), root, _seen + (ref,))
        return {k: resolve(v, root, _seen) for k, v in node.items()}
    if isinstance(node, list):
        return [resolve(v, root, _seen) for v in node]
    return node


@dataclass
class Param:
    name: str
    location: str          # path | query | header
    required: bool
    schema: dict
    example: Any = None


@dataclass
class Operation:
    method: str
    path: str
    operation_id: str
    params: list[Param] = field(default_factory=list)
    body_schema: dict | None = None
    body_required: bool = False
    responses: dict[str, dict | None] = field(default_factory=dict)   # status -> JSON schema (or None)

    @property
    def label(self) -> str:
        return f"{self.method.upper()} {self.path}"

    def response_schema(self, status: int) -> tuple[bool, dict | None]:
        """(documented?, schema) for a status code, honouring 2XX-style ranges and 'default'."""
        for key in (str(status), f"{str(status)[0]}XX", "default"):
            if key in self.responses:
                return True, self.responses[key]
        return False, None


def operations(spec: dict) -> list[Operation]:
    spec = resolve(spec, spec)
    ops: list[Operation] = []
    for path, item in (spec.get("paths") or {}).items():
        shared = item.get("parameters", [])
        for method in METHODS:
            op = item.get(method)
            if not op:
                continue
            params = []
            for p in shared + op.get("parameters", []):
                if p.get("in") in ("path", "query", "header"):
                    params.append(Param(p["name"], p["in"], bool(p.get("required") or p["in"] == "path"),
                                        p.get("schema", {"type": "string"}), p.get("example", p.get("schema", {}).get("example"))))
            body, body_required = None, False
            rb = op.get("requestBody")
            if rb:
                content = rb.get("content", {})
                if "application/json" in content:
                    body = content["application/json"].get("schema", {})
                    body_required = bool(rb.get("required"))
            responses = {}
            for status, r in (op.get("responses") or {}).items():
                schema = (r or {}).get("content", {}).get("application/json", {}).get("schema")
                responses[str(status).upper()] = schema
            ops.append(Operation(method, path, op.get("operationId") or f"{method}_{path}", params, body, body_required, responses))
    return ops
