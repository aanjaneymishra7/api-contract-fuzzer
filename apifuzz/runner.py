"""Turn operations into concrete test cases, send them, and collect responses."""
from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field
from typing import Any, Iterator
from urllib.parse import quote

import requests

from .generate import Generator
from .spec import Operation


@dataclass
class Case:
    op: Operation
    kind: str                       # "valid" or "invalid"
    reason: str
    path_params: dict = field(default_factory=dict)
    query: dict = field(default_factory=dict)
    headers: dict = field(default_factory=dict)
    body: Any = None
    send_body: bool = False

    def url(self, base: str) -> str:
        path = self.op.path
        for k, v in self.path_params.items():
            path = path.replace("{" + k + "}", quote(str(v), safe=""))
        return base.rstrip("/") + path

    def curl(self, base: str) -> str:
        import json, shlex
        from urllib.parse import urlencode
        url = self.url(base) + (("?" + urlencode(self.query, doseq=True)) if self.query else "")
        parts = ["curl", "-X", self.op.method.upper(), shlex.quote(url)]
        for k, v in self.headers.items():
            parts += ["-H", shlex.quote(f"{k}: {v}")]
        if self.send_body:
            parts += ["-H", "'content-type: application/json'", "-d", shlex.quote(json.dumps(self.body, ensure_ascii=False))]
        return " ".join(parts)


@dataclass
class Result:
    case: Case
    status: int | None
    elapsed_ms: float
    content_type: str = ""
    json: Any = None
    is_json: bool = False
    text: str = ""
    error: str | None = None        # network error / timeout


def build_cases(op: Operation, gen: Generator, examples: int, path_values: dict) -> Iterator[Case]:
    def params_for(variant: int):
        pp, q, h = {}, {}, {}
        for p in op.params:
            if p.location == "path":
                pp[p.name] = path_values.get(p.name, p.example if p.example is not None else gen.value(p.schema, 0))
            elif p.required or variant % 2 == 0:
                v = p.example if (variant == 0 and p.example is not None) else gen.value(p.schema, variant)
                (q if p.location == "query" else h)[p.name] = v
        return pp, q, h

    body_needed = op.body_schema is not None
    # 1) valid cases: these must never be answered with a 5xx or an undocumented response
    seen = set()
    for variant in range(max(1, examples)):
        pp, q, h = params_for(variant)
        body = gen.value(op.body_schema, variant) if body_needed else None
        key = repr((pp, q, h, body))
        if key in seen:
            continue
        seen.add(key)
        yield Case(op, "valid", "valid input" if variant == 0 else f"valid input (variant {variant})", pp, q, h, body, body_needed)

    # 2) invalid parameters: each breaks one rule and should get a 4xx
    pp0, q0, h0 = params_for(0)
    body0 = gen.value(op.body_schema, 0) if body_needed else None
    for p in op.params:
        if p.location == "path" and p.name in path_values:
            pass
        for reason, bad in gen.invalid_values(p.schema):
            if bad is None:
                continue          # null can't be expressed in a URL
            pp, q, h = copy.deepcopy(pp0), copy.deepcopy(q0), copy.deepcopy(h0)
            {"path": pp, "query": q, "header": h}[p.location][p.name] = bad
            yield Case(op, "invalid", f"{p.location} parameter '{p.name}': {reason}", pp, q, h, body0, body_needed)
        if p.required and p.location in ("query", "header"):
            pp, q, h = copy.deepcopy(pp0), copy.deepcopy(q0), copy.deepcopy(h0)
            (q if p.location == "query" else h).pop(p.name, None)
            yield Case(op, "invalid", f"missing required {p.location} parameter '{p.name}'", pp, q, h, body0, body_needed)

    # 3) invalid bodies
    if body_needed:
        if op.body_required:
            yield Case(op, "invalid", "missing required request body", pp0, q0, h0, None, False)
        for reason, bad in gen.invalid_bodies(op.body_schema):
            yield Case(op, "invalid", f"body: {reason}", pp0, q0, h0, bad, True)


def send(session: requests.Session, base: str, case: Case, timeout: float, extra_headers: dict) -> Result:
    headers = {**extra_headers, **{k: str(v) for k, v in case.headers.items()}}
    kwargs: dict = {"params": case.query, "headers": headers, "timeout": timeout, "allow_redirects": False}
    if case.send_body:
        kwargs["json"] = case.body
    t0 = time.perf_counter()
    try:
        r = session.request(case.op.method.upper(), case.url(base), **kwargs)
    except requests.RequestException as e:
        return Result(case, None, (time.perf_counter() - t0) * 1000, error=f"{type(e).__name__}: {e}")
    elapsed = (time.perf_counter() - t0) * 1000
    ctype = r.headers.get("content-type", "")
    res = Result(case, r.status_code, elapsed, ctype, text=r.text[:2000])
    if "json" in ctype and r.content:
        try:
            res.json, res.is_json = r.json(), True
        except ValueError:
            pass
    return res
