"""Console, JSON, JUnit XML and HTML reports."""
from __future__ import annotations

import html
import json
from collections import defaultdict
from dataclasses import asdict
from xml.etree import ElementTree as ET

from .checks import ERROR, WARNING, Finding


def group(findings: list[Finding]) -> list[tuple[Finding, int]]:
    """One row per distinct problem (same check, operation and message), with how many cases hit it."""
    groups: dict = defaultdict(list)
    for f in findings:
        groups[(f.severity, f.check, f.operation, f.message)].append(f)
    order = {ERROR: 0, WARNING: 1}
    return sorted(((g[0], len(g)) for g in groups.values()), key=lambda x: (order[x[0].severity], x[0].operation, x[0].check))


def console(summary: dict, findings: list[Finding]) -> str:
    lines = [f"apifuzz: {summary['operations']} operations, {summary['requests']} requests, "
             f"{summary['errors']} errors, {summary['warnings']} warnings"]
    for f, n in group(findings):
        lines.append(f"  [{f.severity.upper()}] {f.operation}  {f.check}  ({n} case{'s' if n > 1 else ''})")
        lines.append(f"      {f.message}")
        lines.append(f"      reproduce: {f.curl}")
    return "\n".join(lines)


def to_json(summary: dict, findings: list[Finding]) -> str:
    return json.dumps({"summary": summary, "findings": [asdict(f) for f in findings]}, indent=2, ensure_ascii=False)


def to_junit(summary: dict, findings: list[Finding], ops: list[str]) -> str:
    """One testcase per operation: failures for errors, so CI dashboards show which endpoint broke."""
    by_op = defaultdict(list)
    for f, n in group(findings):
        by_op[f.operation].append((f, n))
    suite = ET.Element("testsuite", name="apifuzz", tests=str(len(ops)),
                       failures=str(sum(1 for o in ops if any(f.severity == ERROR for f, _ in by_op[o]))), time="0")
    for o in ops:
        tc = ET.SubElement(suite, "testcase", classname="apifuzz", name=o)
        errs = [(f, n) for f, n in by_op[o] if f.severity == ERROR]
        if errs:
            el = ET.SubElement(tc, "failure", message=errs[0][0].message[:200])
            el.text = "\n\n".join(f"{f.check}: {f.message}\nreproduce: {f.curl}" for f, _ in errs)
        warns = [(f, n) for f, n in by_op[o] if f.severity == WARNING]
        if warns:
            ET.SubElement(tc, "system-out").text = "\n".join(f"WARNING {f.check}: {f.message}" for f, _ in warns)
    return ET.tostring(suite, encoding="unicode")


def to_html(summary: dict, findings: list[Finding]) -> str:
    rows = "".join(
        f"<tr class='{f.severity}'><td>{f.severity}</td><td><code>{html.escape(f.operation)}</code></td><td>{f.check}</td>"
        f"<td>{html.escape(f.message)}<details><summary>reproduce ({n} case{'s' if n > 1 else ''})</summary>"
        f"<pre>{html.escape(f.curl)}</pre><pre>{html.escape(f.response)}</pre></details></td></tr>"
        for f, n in group(findings))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>apifuzz report</title>
<style>body{{font-family:system-ui,sans-serif;margin:24px;color:#222}}table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #ddd;padding:8px;text-align:left;vertical-align:top}}tr.error td:first-child{{color:#b00020;font-weight:600}}
tr.warning td:first-child{{color:#8a5a00;font-weight:600}}pre{{white-space:pre-wrap;background:#f6f6f6;padding:8px}}</style></head>
<body><h1>apifuzz report</h1><p>{summary['operations']} operations · {summary['requests']} requests ·
<strong>{summary['errors']} errors</strong> · {summary['warnings']} warnings</p>
<table><thead><tr><th>Severity</th><th>Operation</th><th>Check</th><th>Finding</th></tr></thead><tbody>
{rows or '<tr><td colspan=4>No problems found.</td></tr>'}</tbody></table></body></html>"""
