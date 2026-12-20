"""Shared data structures used across all pipeline stages."""
from dataclasses import dataclass, field, asdict
from typing import Optional

SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")
SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}  # lower = more severe


@dataclass
class Finding:
    severity: str
    issue: str
    file: str = ""
    line: Optional[int] = None
    explanation: Optional[str] = None
    suggested_fix: Optional[str] = None
    confidence: Optional[float] = None
    source: Optional[str] = None          # pylint / bandit / semgrep / eslint / syntax / ai:bug ...
    rule_id: Optional[str] = None
    fix_validated: Optional[bool] = None  # True/False/None(unknown)
    validation_note: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ToolDiagnostic:
    tool: str
    ok: bool
    message: str
