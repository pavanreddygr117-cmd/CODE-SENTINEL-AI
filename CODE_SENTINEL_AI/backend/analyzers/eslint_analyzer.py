import json
import subprocess
from pathlib import Path

from backend.analyzers.base import failed, find_executable, not_installed, ok, run_command
from backend.config import BASE_DIR
from backend.schemas import Finding

CONFIG = BASE_DIR / "deployment" / "eslint.config.mjs"


def parse_output(raw: str, display_name: str) -> list[Finding]:
    data = json.loads(raw) if raw.strip() else []
    out = []
    for f in data:
        for m in f.get("messages", []):
            fatal = m.get("fatal")
            sev = "HIGH" if (fatal or m.get("severity") == 2) else "MEDIUM"
            out.append(Finding(severity=sev, file=display_name, line=m.get("line"), issue=m.get("message", ""),
                               source="eslint", rule_id=m.get("ruleId") or ("parse-error" if fatal else None)))
    return out


def analyze(path: Path, display_name: str, timeout: int = 120):
    exe = find_executable("eslint")
    if not exe:
        return not_installed("eslint", "Run: npm install eslint (in the project folder).")
    try:
        p = run_command([exe, "--config", str(CONFIG), "--format", "json", str(path)], timeout, cwd=path.parent)
        if not p.stdout.strip():
            return failed("eslint", (p.stderr or "no output").strip()[:300])
        return ok("eslint", parse_output(p.stdout, display_name))
    except subprocess.TimeoutExpired:
        return failed("eslint", f"timed out after {timeout}s")
    except (json.JSONDecodeError, OSError) as e:
        return failed("eslint", str(e))
