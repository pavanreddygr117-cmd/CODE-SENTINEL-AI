import json
import subprocess
from pathlib import Path

from backend.analyzers.base import (failed, not_installed, ok, python_cmd,
                                    python_module_available, run_command)
from backend.schemas import Finding

_SEV = {"fatal": "HIGH", "error": "HIGH", "warning": "MEDIUM", "refactor": "LOW",
        "convention": "LOW", "info": "INFO"}


def parse_output(raw: str, display_name: str) -> list[Finding]:
    items = json.loads(raw) if raw.strip() else []
    return [Finding(severity=_SEV.get(i.get("type", ""), "LOW"), file=display_name, line=i.get("line"),
                    issue=i.get("message", ""), source="pylint",
                    rule_id=f"{i.get('message-id', '')} {i.get('symbol', '')}".strip()) for i in items]


def analyze(path: Path, display_name: str, timeout: int = 120):
    if not python_module_available("pylint"):
        return not_installed("pylint", "Run: pip install pylint")
    try:
        p = run_command(python_cmd("pylint") + ["--output-format=json", "--score=n", str(path)], timeout)
        return ok("pylint", parse_output(p.stdout, display_name))
    except subprocess.TimeoutExpired:
        return failed("pylint", f"timed out after {timeout}s")
    except (json.JSONDecodeError, OSError) as e:
        return failed("pylint", str(e))
