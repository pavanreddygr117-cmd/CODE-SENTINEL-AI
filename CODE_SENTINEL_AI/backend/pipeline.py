"""Orchestrates INPUT -> PARSER -> ANALYZER -> CONTEXT -> LLM -> POST-PROCESSING -> STORAGE."""
from dataclasses import dataclass, field

from backend.ai_engine.bug_explainer import run_ai_analysis
from backend.ai_engine.prompts import DEFAULT_KINDS
from backend.analyzers.runner import run_static_analysis
from backend.config import Settings
from backend.context_builder import build_context
from backend.database import models
from backend.preprocessing.chunker import chunk_code
from backend.preprocessing.language_detector import detect_language
from backend.preprocessing.parser import parse_source
from backend.processing.deduplication import deduplicate
from backend.processing.validation import validate_findings
from backend.schemas import Finding


@dataclass
class ReviewResult:
    review_id: int
    filename: str
    language: str
    findings: list[Finding]
    diagnostics: list[str] = field(default_factory=list)   # tool/AI problems, shown to the user
    summary: str = ""


def _summary(findings: list[Finding]) -> str:
    if not findings:
        return "No issues were reported."
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    return f"{len(findings)} issue(s): " + ", ".join(f"{n} {s.lower()}" for s, n in counts.items())


def analyze_text(settings: Settings, filename: str, text: str, llm_client=None, use_ai: bool = True,
                 kinds=DEFAULT_KINDS, only_lines: set[int] | None = None,
                 language: str | None = None) -> tuple[str, list[Finding], list[str], int]:
    """Pure analysis (no DB). Returns (language, findings, diagnostics, total_lines)."""
    language = language or detect_language(filename, text)
    diagnostics: list[str] = []
    parsed = parse_source(language, text)
    findings: list[Finding] = [
        Finding("HIGH", f"Syntax error: {e.message}", filename, e.line, source="syntax", rule_id="syntax-error",
                explanation="The code cannot be parsed, so it will not run until this is fixed.", confidence=0.95)
        for e in parsed.syntax_errors]

    static, diags = run_static_analysis(language, filename, text, settings.static_tool_timeout, settings.semgrep_config)
    findings += static
    diagnostics += [d.message for d in diags if not d.ok]

    if use_ai:
        if llm_client is None:
            diagnostics.append("AI analysis skipped: LLM is not configured (set LLM_API_KEY and LLM_MODEL).")
        else:
            ctx = build_context(filename, language, text, parsed, chunk_code(text, parsed.symbols), static)
            ai_findings, ai_errors = run_ai_analysis(llm_client, ctx, kinds)
            findings += ai_findings
            diagnostics += ai_errors + ctx.notes

    total = len(text.splitlines())
    findings = validate_findings(deduplicate(findings), total, language)
    if only_lines is not None:   # pull-request mode: keep only findings on changed lines
        findings = [f for f in findings if f.line in only_lines]
    return language, findings, diagnostics, total


def review_code(settings: Settings, filename: str, text: str, llm_client=None, use_ai: bool = True,
                repository: str | None = None, pr_number: int | None = None, head_sha: str | None = None,
                only_lines: set[int] | None = None, kinds=DEFAULT_KINDS) -> ReviewResult:
    db = settings.database_path
    language = detect_language(filename, text)
    review_id = models.create_review(db, filename, language, repository, pr_number, head_sha)
    try:
        language, findings, diagnostics, _ = analyze_text(settings, filename, text, llm_client, use_ai, kinds,
                                                          only_lines, language)
        for f in findings:
            models.add_finding(db, review_id, f)
        summary = _summary(findings)
        models.set_review_status(db, review_id, "completed", summary)
        return ReviewResult(review_id, filename, language, findings, diagnostics, summary)
    except Exception:
        models.set_review_status(db, review_id, "failed", "Analysis failed unexpectedly.")
        raise
