"""Shared helpers for static analysis tools. Tools are run with argument lists (never a shell)."""
import importlib.util
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from backend.schemas import Finding, ToolDiagnostic


@dataclass
class AnalyzerResult:
    tool: str
    findings: list[Finding] = field(default_factory=list)
    diagnostic: ToolDiagnostic | None = None


def python_module_available(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def find_executable(name: str) -> str | None:
    """Look on PATH, plus the local node_modules/.bin for npm-installed tools (Windows .cmd included)."""
    found = shutil.which(name)
    if found:
        return found
    for base in (Path.cwd(), Path(__file__).resolve().parents[2]):
        for suffix in ("", ".cmd"):
            cand = base / "node_modules" / ".bin" / f"{name}{suffix}"
            if cand.exists():
                return str(cand)
    return None


def run_command(cmd: list[str], timeout: int, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd,
                          encoding="utf-8", errors="replace", shell=False)


def python_cmd(module: str) -> list[str]:
    return [sys.executable, "-m", module]


def not_installed(tool: str, hint: str) -> AnalyzerResult:
    return AnalyzerResult(tool, [], ToolDiagnostic(tool, False, f"{tool} is not installed. {hint}"))


def failed(tool: str, message: str) -> AnalyzerResult:
    return AnalyzerResult(tool, [], ToolDiagnostic(tool, False, f"{tool} failed: {message}"))


def ok(tool: str, findings: list[Finding]) -> AnalyzerResult:
    return AnalyzerResult(tool, findings, ToolDiagnostic(tool, True, f"{tool} ran: {len(findings)} finding(s)"))
