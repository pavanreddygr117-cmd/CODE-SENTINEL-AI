import json
import subprocess
from pathlib import Path

from backend.analyzers.base import (failed, not_installed, ok, python_cmd,
                                    python_module_available, run_command)
from backend.schemas import Finding

_SEV = {"HIGH": "HIGH", "MEDIUM": "MEDIUM", "LOW": "LOW"}


def parse_output(raw: str, display_name: str) -> list[Finding]:
    data = json.loads(raw) if raw.strip() else {}
    out = []
    for r in data.get("results", []):
        out.append(Finding(severity=_SEV.get(r.get("issue_severity", "LOW"), "LOW"), file=display_name,
                           line=r.get("line_number"), issue=r.get("issue_text", ""), source="bandit",
                           rule_id=r.get("test_id")))
    return out


def analyze(path: Path, display_name: str, timeout: int = 120):
    if not python_module_available("bandit"):
        return not_installed("bandit", "Run: pip install bandit")
    try:
        # exit code 1 simply means "issues found"
        p = run_command(python_cmd("bandit") + ["-f", "json", "-q", str(path)], timeout)
        return ok("bandit", parse_output(p.stdout, display_name))
    except subprocess.TimeoutExpired:
        return failed("bandit", f"timed out after {timeout}s")
    except (json.JSONDecodeError, OSError) as e:
        return failed("bandit", str(e))
