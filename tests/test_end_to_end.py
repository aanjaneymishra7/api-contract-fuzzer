"""apifuzz against the demo API: no false alarms on the clean version, every planted bug on the buggy one."""
import json
from xml.etree import ElementTree as ET

from apifuzz.cli import main, run
from conftest import SPEC


def kinds(findings):
    return {(f.severity, f.check, f.operation) for f in findings}


def test_clean_api_has_no_findings(clean_api):
    summary, findings, ops = run(SPEC, clean_api, allow_delete=True)
    assert findings == [], [f.message for f in findings]
    assert summary["operations"] == 4 and summary["requests"] >= 40


def test_every_planted_bug_is_found(buggy_api):
    summary, findings, _ = run(SPEC, buggy_api, allow_delete=True)
    k = kinds(findings)
    msgs = " | ".join(f.message + " " + f.case + " " + f.curl for f in findings)
    assert ("error", "server_error", "POST /books") in k and "\\u0928" not in msgs        # BUG 1: unicode title crash
    assert ("error", "invalid_input_accepted", "POST /books") in k and "copies': below minimum 0" in msgs   # BUG 2
    assert ("error", "schema_mismatch", "GET /books/{bookId}") in k and "year: '1969' is not of type 'integer'" in msgs   # BUG 3
    assert ("error", "server_error", "GET /books") in k and "limit=0" in msgs              # BUG 4
    assert ("warning", "undocumented_status", "DELETE /books/{bookId}") in k               # BUG 5
    assert ("warning", "invalid_input_accepted", "POST /books") in k                        # BUG 6
    assert summary["errors"] >= 5


def test_delete_is_skipped_unless_allowed(clean_api):
    _, _, ops = run(SPEC, clean_api)
    assert "DELETE /books/{bookId}" not in ops


def test_same_seed_sends_the_same_requests(clean_api):
    from apifuzz.generate import Generator
    from apifuzz.runner import build_cases
    from apifuzz.spec import load_spec, operations
    op = [o for o in operations(load_spec(SPEC)) if o.label == "POST /books"][0]
    a = [(c.reason, c.body) for c in build_cases(op, Generator(5), 6, {})]
    b = [(c.reason, c.body) for c in build_cases(op, Generator(5), 6, {})]
    assert a == b and len(a) > 20


def test_cli_exit_codes_and_reports(buggy_api, clean_api, tmp_path, capsys):
    j, x, h = tmp_path / "r.json", tmp_path / "nested" / "dir" / "r.xml", tmp_path / "r.html"
    assert main([SPEC, "--base-url", buggy_api, "--allow-delete", "--json", str(j), "--junit", str(x), "--html", str(h)]) == 1
    report = json.loads(j.read_text())
    assert report["summary"]["errors"] == sum(f["severity"] == "error" for f in report["findings"]) > 0
    suite = ET.parse(x).getroot()
    assert suite.get("tests") == "4" and int(suite.get("failures")) == 3                # GET /books, POST /books, GET /books/{id}
    assert "limit=0" in suite.find("testcase[@name='GET /books']/failure").text
    assert "server_error" in h.read_text() and "<details>" in h.read_text()
    assert main([SPEC, "--base-url", buggy_api, "--fail-on", "never"]) == 0
    assert main([SPEC, "--base-url", clean_api]) == 0
    assert main([SPEC, "--base-url", clean_api, "--fail-on", "warning"]) == 0
    assert main(["missing.yaml", "--base-url", clean_api]) == 2
    out = capsys.readouterr().out
    assert "reproduce: curl" in out


def test_include_filter_and_headers(clean_api):
    summary, _, ops = run(SPEC, clean_api, include=["getBook"], headers={"Authorization": "Bearer t"})
    assert ops == ["GET /books/{bookId}"]

