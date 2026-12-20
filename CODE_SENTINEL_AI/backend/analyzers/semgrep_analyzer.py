import json
import subprocess
from pathlib import Path

from backend.analyzers.base import failed, find_executable, not_installed, ok, run_command
from backend.schemas import Finding

_SEV = {"ERROR": "HIGH", "WARNING": "MEDIUM", "INFO": "LOW"}


def parse_output(raw: str, display_name: str) -> list[Finding]:
    data = json.loads(raw) if raw.strip() else {}
    out = []
    for r in data.get("results", []):
        extra = r.get("extra", {})
        out.append(Finding(severity=_SEV.get(extra.get("severity", "INFO"), "LOW"), file=display_name,
                           line=r.get("start", {}).get("line"), issue=extra.get("message", ""),
                           source="semgrep", rule_id=r.get("check_id")))
    return out


def analyze(path: Path, display_name: str, timeout: int = 120, config: str = "auto"):
    exe = find_executable("semgrep")
    if not exe:
        return not_installed("semgrep", "Run: pip install semgrep (on Windows, WSL or Docker is recommended).")
    try:
        p = run_command([exe, "--config", config, "--json", "--quiet", "--disable-version-check", str(path)], timeout)
        if p.returncode not in (0, 1) and not p.stdout.strip():
            return failed("semgrep", (p.stderr or "unknown error").strip()[:300])
        return ok("semgrep", parse_output(p.stdout, display_name))
    except subprocess.TimeoutExpired:
        return failed("semgrep", f"timed out after {timeout}s")
    except (json.JSONDecodeError, OSError) as e:
        return failed("semgrep", str(e))
