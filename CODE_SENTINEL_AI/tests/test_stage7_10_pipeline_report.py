import json

import pytest

from backend.config import load_settings
from backend.database import models
from backend.database.db import init_db
from backend.output import github_comments, report_generator
from backend.pipeline import review_code
from backend.schemas import Finding

CODE = ("import subprocess\n\n"
        "def run(cmd):\n"
        "    subprocess.call(cmd, shell=True)\n"
        "    return 1 / 0\n")


class FakeLLM:
    def __init__(self, reply): self.reply, self.calls = reply, 0
    def complete(self, system, user):
        self.calls += 1
        return self.reply


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'p.db').as_posix()}")
    s = load_settings(); init_db(s.database_path)
    return s


AI = json.dumps([{"severity": "CRITICAL", "line": 4, "issue": "Command injection via shell=True",
                  "explanation": "Attacker-controlled text can run arbitrary commands.",
                  "suggested_fix": "subprocess.call(cmd.split())", "confidence": 0.9},
                 {"severity": "HIGH", "line": 5, "issue": "Division by zero always raises", "explanation": "1/0 crashes.",
                  "suggested_fix": "return 1", "confidence": 0.99}])


def test_full_pipeline_with_fake_llm_stores_everything(settings):
    llm = FakeLLM(AI)
    res = review_code(settings, "bad.py", CODE, llm_client=llm, kinds=("bug",))
    assert llm.calls == 1
    sources = {f.source for f in res.findings}
    assert any("ai:bug" in s for s in sources) and any("bandit" in s for s in sources)
    top = res.findings[0]
    assert top.severity == "CRITICAL" and top.line == 4 and top.fix_validated is True
    stored = models.get_review(settings.database_path, res.review_id)
    assert stored["status"] == "completed" and len(stored["findings"]) == len(res.findings)
    assert models.get_stats(settings.database_path)["critical"] >= 1


def test_pipeline_without_llm_reports_diagnostic_and_static_results(settings):
    res = review_code(settings, "bad.py", CODE, llm_client=None)
    assert any("LLM is not configured" in d for d in res.diagnostics)
    assert any(f.source and "bandit" in f.source for f in res.findings)


def test_syntax_error_becomes_finding(settings):
    res = review_code(settings, "broken.py", "def f(:\n  pass\n", use_ai=False)
    assert any(f.source and "syntax" in f.source and f.line == 1 for f in res.findings)


def test_clean_code(settings):
    res = review_code(settings, "ok.py", '"""Doc."""\n\n\ndef add(a, b):\n    """Add."""\n    return a + b\n', use_ai=False)
    assert not [f for f in res.findings if f.severity in ("HIGH", "CRITICAL")]


def test_only_lines_filter_for_pull_requests(settings):
    res = review_code(settings, "bad.py", CODE, llm_client=FakeLLM(AI), kinds=("bug",), only_lines={5})
    assert res.findings and all(f.line == 5 for f in res.findings)


def test_llm_failure_keeps_static_results(settings):
    class Boom:
        def complete(self, s, u):
            from backend.ai_engine.llm_client import LLMError
            raise LLMError("service down")
    res = review_code(settings, "bad.py", CODE, llm_client=Boom(), kinds=("bug",))
    assert any("failed" in d for d in res.diagnostics) and res.findings


def test_reports_json_and_pdf(settings):
    res = review_code(settings, "bad.py", CODE, llm_client=FakeLLM(AI), kinds=("bug",), repository="o/r")
    rev = models.get_review(settings.database_path, res.review_id)
    rep = report_generator.build_report([rev], "Demo")
    assert rep["summary"]["total_issues"] == len(rev["findings"]) and rep["repositories"] == ["o/r"]
    assert json.loads(report_generator.report_to_json(rep))["product"] == "CODE SENTINEL AI"
    pdf = report_generator.report_to_pdf(rep)
    assert pdf.startswith(b"%PDF") and len(pdf) > 1500


def test_pdf_with_hostile_text_and_empty(settings):
    rev = {"id": 1, "file_name": "<b>x</b>.py", "language": "python", "status": "completed", "summary": "s",
           "created_at": "now", "repository": None,
           "findings": [{"severity": "HIGH", "issue": "<script>&</script>", "line": 1, "explanation": "a < b",
                         "suggested_fix": "x = '<tag>'", "fix_validated": 0, "confidence": 0.5, "source": "t", "rule_id": None, "fixed": 0}]}
    assert report_generator.report_to_pdf(report_generator.build_report([rev])).startswith(b"%PDF")
    assert report_generator.report_to_pdf(report_generator.build_report([])).startswith(b"%PDF")


def test_github_review_payload():
    f1 = Finding("HIGH", "bug", "a.py", 5, explanation="why", suggested_fix="x=1", fix_validated=True, source="ai:bug", confidence=0.8)
    f2 = Finding("LOW", "style", "a.py", 99)
    payload = github_comments.build_review_payload({"a.py": [f1, f2]}, {"a.py": {4, 5}}, "abc123")
    assert payload["commit_id"] == "abc123" and payload["event"] == "COMMENT"
    assert len(payload["comments"]) == 1 and payload["comments"][0]["line"] == 5
    assert "Not attached" in payload["body"] and "style" in payload["body"] and "automatically" in payload["body"]
