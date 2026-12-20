"""Chooses and runs the right static analysers for a language."""
import tempfile
from pathlib import Path

from backend.analyzers import bandit_analyzer, eslint_analyzer, pylint_analyzer, semgrep_analyzer
from backend.schemas import Finding, ToolDiagnostic

TOOLS_BY_LANGUAGE = {
    "python": ("pylint", "bandit", "semgrep"),
    "javascript": ("eslint", "semgrep"),
    "java": ("semgrep",),
    "c": ("semgrep",),
    "cpp": ("semgrep",),
}


def run_static_analysis(language: str, filename: str, text: str, timeout: int = 120,
                        semgrep_config: str = "auto") -> tuple[list[Finding], list[ToolDiagnostic]]:
    findings: list[Finding] = []
    diags: list[ToolDiagnostic] = []
    tools = TOOLS_BY_LANGUAGE.get(language, ())
    if not tools:
        return findings, [ToolDiagnostic("static", False, f"No static analysers configured for '{language}'.")]
    with tempfile.TemporaryDirectory(prefix="sentinel_") as d:
        path = Path(d) / Path(filename).name   # name already sanitised upstream; .name guards anyway
        path.write_text(text, encoding="utf-8")
        for tool in tools:
            if tool == "pylint":
                res = pylint_analyzer.analyze(path, filename, timeout)
            elif tool == "bandit":
                res = bandit_analyzer.analyze(path, filename, timeout)
            elif tool == "eslint":
                res = eslint_analyzer.analyze(path, filename, timeout)
            else:
                res = semgrep_analyzer.analyze(path, filename, timeout, semgrep_config)
            findings += res.findings
            if res.diagnostic:
                diags.append(res.diagnostic)
    return findings, diags


def tool_status() -> list[ToolDiagnostic]:
    """Which tools are installed (used by the Settings page)."""
    from backend.analyzers.base import find_executable, python_module_available
    return [
        ToolDiagnostic("pylint", python_module_available("pylint"), "installed" if python_module_available("pylint") else "missing: pip install pylint"),
        ToolDiagnostic("bandit", python_module_available("bandit"), "installed" if python_module_available("bandit") else "missing: pip install bandit"),
        ToolDiagnostic("semgrep", bool(find_executable("semgrep")), "installed" if find_executable("semgrep") else "missing: pip install semgrep"),
        ToolDiagnostic("eslint", bool(find_executable("eslint")), "installed" if find_executable("eslint") else "missing: npm install eslint"),
    ]
