import json
import shutil
from pathlib import Path

import pytest

from backend.analyzers import bandit_analyzer, eslint_analyzer, pylint_analyzer, semgrep_analyzer
from backend.analyzers.base import find_executable
from backend.analyzers.runner import run_static_analysis, tool_status

BAD_PY = "import os, subprocess\n\ndef f(cmd):\n    subprocess.call(cmd, shell=True)\n    x = 1\n    return undefined_name\n"
BAD_JS = "var a = 1;\nif (a == 2) { eval('x'); }\n"


def test_parse_pylint_sample():
    raw = json.dumps([{"type": "error", "line": 3, "message": "boom", "message-id": "E1101", "symbol": "no-member"}])
    f = pylint_analyzer.parse_output(raw, "a.py")[0]
    assert (f.severity, f.line, f.source, f.rule_id) == ("HIGH", 3, "pylint", "E1101 no-member")


def test_parse_bandit_sample():
    raw = json.dumps({"results": [{"issue_severity": "HIGH", "line_number": 4, "issue_text": "shell", "test_id": "B602"}]})
    assert bandit_analyzer.parse_output(raw, "a.py")[0].rule_id == "B602"


def test_parse_semgrep_sample():
    raw = json.dumps({"results": [{"check_id": "r.x", "start": {"line": 7}, "extra": {"severity": "ERROR", "message": "m"}}]})
    f = semgrep_analyzer.parse_output(raw, "a.py")[0]
    assert (f.severity, f.line, f.source) == ("HIGH", 7, "semgrep")


def test_parse_eslint_sample():
    raw = json.dumps([{"messages": [{"severity": 2, "line": 2, "message": "no eval", "ruleId": "no-eval"},
                                    {"fatal": True, "line": 1, "message": "Parsing error", "ruleId": None}]}])
    out = eslint_analyzer.parse_output(raw, "a.js")
    assert [o.severity for o in out] == ["HIGH", "HIGH"] and out[1].rule_id == "parse-error"


def test_garbage_output_is_not_a_crash(tmp_path, monkeypatch):
    with pytest.raises(json.JSONDecodeError):
        pylint_analyzer.parse_output("not json", "a.py")
    # ...but the analyze() wrapper converts that into a diagnostic
    monkeypatch.setattr(pylint_analyzer, "run_command", lambda *a, **k: type("P", (), {"stdout": "garbage"})())
    p = tmp_path / "a.py"; p.write_text("x=1")
    r = pylint_analyzer.analyze(p, "a.py")
    assert r.diagnostic and not r.diagnostic.ok and not r.findings


def test_missing_tool_gives_diagnostic(monkeypatch, tmp_path):
    monkeypatch.setattr(semgrep_analyzer, "find_executable", lambda n: None)
    p = tmp_path / "a.py"; p.write_text("x=1")
    r = semgrep_analyzer.analyze(p, "a.py")
    assert not r.diagnostic.ok and "not installed" in r.diagnostic.message


def test_live_pylint_and_bandit():
    findings, diags = run_static_analysis("python", "bad.py", BAD_PY, semgrep_config="p/python")
    by_tool = {d.tool: d for d in diags}
    assert by_tool["pylint"].ok and by_tool["bandit"].ok
    assert any(f.source == "bandit" and f.rule_id == "B602" and f.line == 4 for f in findings)
    assert any(f.source == "pylint" and "undefined" in f.issue.lower() for f in findings)


@pytest.mark.skipif(find_executable("eslint") is None, reason="eslint not installed")
def test_live_eslint():
    findings, diags = run_static_analysis("javascript", "bad.js", BAD_JS)
    assert any(f.rule_id == "no-eval" and f.line == 2 for f in findings)
    findings, _ = run_static_analysis("javascript", "broken.js", "function a( {")
    assert any(f.rule_id == "parse-error" for f in findings)


def test_unknown_language():
    f, d = run_static_analysis("cobol", "a.cbl", "x")
    assert not f and not d[0].ok


def test_tool_status_lists_four():
    assert {t.tool for t in tool_status()} == {"pylint", "bandit", "semgrep", "eslint"}
