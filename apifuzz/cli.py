"""Command line: apifuzz SPEC --base-url URL [options]."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import requests

from . import __version__
from .checks import ERROR, WARNING, check
from .generate import Generator
from .report import console, to_html, to_json, to_junit
from .runner import build_cases, send
from .spec import load_spec, operations

DESTRUCTIVE = {"delete"}


def run(spec_path, base_url, *, seed=0, examples=6, timeout=10.0, max_ms=2000.0, headers=None, path_values=None,
        include=None, allow_delete=False, session=None):
    ops = operations(load_spec(spec_path))
    if include:
        ops = [o for o in ops if any(s in o.label or s == o.operation_id for s in include)]
    if not allow_delete:
        ops = [o for o in ops if o.method not in DESTRUCTIVE]
    gen, s = Generator(seed), session or requests.Session()
    findings, n = [], 0
    for op in ops:
        for case in build_cases(op, gen, examples, path_values or {}):
            n += 1
            findings += check(send(s, base_url, case, timeout, headers or {}), base_url, max_ms)
    summary = {"operations": len(ops), "requests": n,
               "errors": sum(f.severity == ERROR for f in findings), "warnings": sum(f.severity == WARNING for f in findings)}
    return summary, findings, [o.label for o in ops]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="apifuzz", description="Contract and fuzz testing for REST APIs described by OpenAPI 3.")
    ap.add_argument("spec", help="OpenAPI 3 file (YAML or JSON)")
    ap.add_argument("--base-url", required=True, help="where the API runs, e.g. http://localhost:8000")
    ap.add_argument("--examples", type=int, default=6, help="valid variants per operation (default 6)")
    ap.add_argument("--seed", type=int, default=0, help="random seed; the same seed sends the same requests")
    ap.add_argument("--timeout", type=float, default=10.0, help="seconds per request")
    ap.add_argument("--max-response-ms", type=float, default=2000.0, help="slower responses are reported as warnings")
    ap.add_argument("-H", "--header", action="append", default=[], help="extra header, e.g. -H 'Authorization: Bearer x'")
    ap.add_argument("--path-value", action="append", default=[], help="fixed path parameter, e.g. --path-value id=1")
    ap.add_argument("--include", action="append", help="only operations whose 'METHOD /path' or operationId contains this")
    ap.add_argument("--allow-delete", action="store_true", help="also fuzz DELETE operations (off by default: they destroy data)")
    ap.add_argument("--json", help="write a JSON report"); ap.add_argument("--junit", help="write a JUnit XML report")
    ap.add_argument("--html", help="write an HTML report")
    ap.add_argument("--fail-on", choices=["error", "warning", "never"], default="error", help="exit 1 when findings reach this severity")
    ap.add_argument("--version", action="version", version=f"apifuzz {__version__}")
    a = ap.parse_args(argv)

    headers = {}
    for h in a.header:
        k, sep, v = h.partition(":")
        if not sep:
            ap.error(f"header must look like 'Name: value', got {h!r}")
        headers[k.strip()] = v.strip()
    path_values = {}
    for pv in a.path_value:
        k, sep, v = pv.partition("=")
        if not sep:
            ap.error(f"--path-value must look like name=value, got {pv!r}")
        path_values[k] = v

    try:
        summary, findings, ops = run(a.spec, a.base_url, seed=a.seed, examples=a.examples, timeout=a.timeout, max_ms=a.max_response_ms,
                                     headers=headers, path_values=path_values, include=a.include, allow_delete=a.allow_delete)
    except (OSError, ValueError) as e:
        print(f"apifuzz: {e}", file=sys.stderr)
        return 2
    print(console(summary, findings))
    for path, content in ((a.json, lambda: to_json(summary, findings)), (a.junit, lambda: to_junit(summary, findings, ops)),
                          (a.html, lambda: to_html(summary, findings))):
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(content(), encoding="utf-8")
    if a.fail_on == "never":
        return 0
    if summary["errors"] or (a.fail_on == "warning" and summary["warnings"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
