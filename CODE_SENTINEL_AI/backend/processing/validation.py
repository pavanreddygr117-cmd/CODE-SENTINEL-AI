"""Finding validation and syntax checks for AI-suggested fixes. Fixes are NEVER executed here."""
import ast
import subprocess
import tempfile
import textwrap
from pathlib import Path

from backend.analyzers.base import find_executable
from backend.preprocessing.parser import _scan_brackets
from backend.schemas import Finding


def _check_python(code: str) -> tuple[bool | None, str]:
    code = textwrap.dedent(code)
    for wrapped in (code, "def _f():\n" + textwrap.indent(code, "    "), "class _C:\n" + textwrap.indent(code, "    ")):
        try:
            ast.parse(wrapped)
            return True, "Suggested fix parses as valid Python."
        except (SyntaxError, ValueError):
            continue
    return False, "Suggested fix is not valid Python syntax."


def _check_javascript(code: str) -> tuple[bool | None, str]:
    node = find_executable("node")
    if not node:
        issues = _scan_brackets(code)
        return (False, f"Unbalanced brackets: {issues[0].message}") if issues else (None, "Node.js not found; only bracket balance was checked.")
    for wrapped in (code, "function _f(){\n" + code + "\n}"):
        with tempfile.TemporaryDirectory(prefix="sentinel_fix_") as d:
            p = Path(d) / "fix.js"
            p.write_text(wrapped, encoding="utf-8")
            try:
                r = subprocess.run([node, "--check", str(p)], capture_output=True, timeout=15, shell=False)
            except (subprocess.TimeoutExpired, OSError):
                return None, "Could not run the JavaScript syntax check."
            if r.returncode == 0:
                return True, "Suggested fix passes `node --check` (syntax only)."
    return False, "Suggested fix is not valid JavaScript syntax."


def validate_fix_syntax(language: str, code: str) -> tuple[bool | None, str]:
    """True = syntax OK, False = syntax broken, None = could not be verified."""
    if not code or not code.strip():
        return None, "No fix provided."
    if language == "python":
        return _check_python(code)
    if language == "javascript":
        return _check_javascript(code)
    issues = _scan_brackets(code)
    if issues:
        return False, f"Unbalanced brackets: {issues[0].message}"
    return None, "Brackets look balanced; a full compile was not performed for this language."


def validate_findings(findings: list[Finding], total_lines: int, language: str) -> list[Finding]:
    """Drop impossible line numbers, cap unsupported certainty, and syntax-check suggested fixes."""
    for f in findings:
        if f.line is not None and not 1 <= f.line <= total_lines:
            f.line = None
        if (f.source or "").startswith("ai:") and f.line is None and f.confidence is not None:
            f.confidence = min(f.confidence, 0.6)   # no line evidence -> no high confidence
        if f.suggested_fix:
            f.fix_validated, f.validation_note = validate_fix_syntax(language, f.suggested_fix)
    return findings
