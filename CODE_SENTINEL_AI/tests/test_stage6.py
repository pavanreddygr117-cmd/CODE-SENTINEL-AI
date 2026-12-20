import subprocess

from backend.processing import sandbox
from backend.processing.deduplication import deduplicate, rank
from backend.processing.validation import validate_findings, validate_fix_syntax
from backend.schemas import Finding


def F(sev, issue, line, **kw):
    return Finding(sev, issue, "a.py", line, **kw)


def test_dedup_merges_tool_and_ai():
    tool = F("MEDIUM", "Use of shell=True is dangerous", 4, source="bandit", rule_id="B602")
    ai = F("HIGH", "Shell command injection via shell=True", 4, source="ai:security",
           explanation="User input reaches the shell", suggested_fix="subprocess.call(cmd)", confidence=0.9)
    out = deduplicate([tool, ai])
    assert len(out) == 1
    m = out[0]
    assert m.severity == "HIGH" and m.rule_id == "B602" and m.explanation and m.suggested_fix and m.confidence == 0.9
    assert m.source == "bandit+ai:security"


def test_dedup_keeps_different_lines_and_topics():
    out = deduplicate([F("LOW", "unused import os", 1), F("LOW", "unused import os", 2), F("HIGH", "sql injection", 1)])
    assert len(out) == 3


def test_dedup_identical_rule_same_line():
    out = deduplicate([F("LOW", "x", 5, rule_id="R1"), F("LOW", "totally different words", 5, rule_id="R1")])
    assert len(out) == 1


def test_rank_orders_by_severity_then_line():
    out = rank([F("LOW", "a", 1), F("CRITICAL", "b", 9), F("HIGH", "c", 2), F("HIGH", "d", 1), F("HIGH", "e", None)])
    assert [f.issue for f in out] == ["b", "d", "c", "e", "a"]


def test_fix_syntax_python():
    assert validate_fix_syntax("python", "def f():\n    return 1")[0] is True
    assert validate_fix_syntax("python", "    return x + 1")[0] is True        # indented fragment
    assert validate_fix_syntax("python", "def f(:\n")[0] is False
    assert validate_fix_syntax("python", "  ")[0] is None


def test_fix_syntax_javascript_and_others():
    assert validate_fix_syntax("javascript", "const a = 1;")[0] is True
    assert validate_fix_syntax("javascript", "return a + 1;")[0] is True          # fragment inside function
    assert validate_fix_syntax("javascript", "function (")[0] is False
    assert validate_fix_syntax("java", "int a() { return 1; }")[0] is None
    assert validate_fix_syntax("c", "int a() { return 1;")[0] is False


def test_validate_findings_clamps_and_marks():
    fs = [F("HIGH", "x", 500, source="ai:bug", confidence=0.95, suggested_fix="return 1"),
          F("LOW", "y", 3, suggested_fix="def (:")]
    out = validate_findings(fs, total_lines=10, language="python")
    assert out[0].line is None and out[0].confidence == 0.6 and out[0].fix_validated is True
    assert out[1].fix_validated is False and out[1].validation_note


def test_docker_command_is_locked_down():
    from pathlib import Path
    cmd = sandbox.build_docker_command(Path("/tmp/x"), "python:3.12-slim", ["python", "main.py"], "n1")
    s = " ".join(cmd)
    for flag in ("--network none", "--read-only", "--cap-drop ALL", "no-new-privileges", "--pids-limit 64",
                 "--memory 128m", "--cpus 0.5", "/tmp/x:/work:ro", "--user 65534:65534"):
        assert flag in s
    assert cmd[-2:] == ["python", "main.py"]


def test_sandbox_unavailable_without_docker(monkeypatch):
    monkeypatch.setattr(sandbox.shutil, "which", lambda n: None)
    r = sandbox.check_fix_in_sandbox("python", "print(1)")
    assert r.status == "unavailable"
    assert sandbox.check_fix_in_sandbox("cobol", "x").status == "unsupported"


def test_sandbox_timeout_removes_container(monkeypatch):
    calls = []
    monkeypatch.setattr(sandbox.shutil, "which", lambda n: "/usr/bin/docker")
    def fake_run(cmd, **kw):
        calls.append(cmd)
        if cmd[1] == "run":
            raise subprocess.TimeoutExpired(cmd, 1)
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    r = sandbox.run_in_sandbox("python", {"main.py": "while True: pass"}, ["python", "main.py"], timeout=1)
    assert r.status == "timeout" and calls[-1][:3] == ["docker", "rm", "-f"]


def test_sandbox_result_mapping(monkeypatch):
    monkeypatch.setattr(sandbox.shutil, "which", lambda n: "/usr/bin/docker")
    monkeypatch.setattr(sandbox.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "E" * 9000))
    r = sandbox.run_tests_in_sandbox("python", {"../../evil.py": "x"})
    assert r.status == "failed" and len(r.output) == 4000
