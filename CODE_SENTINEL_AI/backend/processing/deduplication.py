"""Merges findings that describe the same problem and ranks the result by severity."""
import re
from difflib import SequenceMatcher

from backend.schemas import SEVERITY_RANK, Finding

_STOP = {"the", "a", "an", "is", "of", "to", "in", "and", "or", "for", "with", "this", "that", "be", "it", "on", "by", "not", "may", "can"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9_]+", text.lower()) if w not in _STOP and len(w) > 2}


def _similar(a: Finding, b: Finding) -> bool:
    if a.line != b.line:
        return False
    if a.rule_id and a.rule_id == b.rule_id:
        return True
    ta, tb = a.issue.lower(), b.issue.lower()
    if SequenceMatcher(None, ta, tb).ratio() >= 0.6:
        return True
    wa, wb = _words(ta), _words(tb)
    if not (wa and wb):
        return False
    inter = len(wa & wb)
    return inter / len(wa | wb) >= 0.34 or (inter >= 2 and inter / min(len(wa), len(wb)) >= 0.5)


def _merge(base: Finding, other: Finding) -> Finding:
    keep, extra = (base, other) if SEVERITY_RANK[base.severity] <= SEVERITY_RANK[other.severity] else (other, base)
    sources = [s for s in dict.fromkeys(filter(None, (base.source or "").split("+") + (other.source or "").split("+")))]
    ai = base if (base.source or "").startswith("ai:") else other if (other.source or "").startswith("ai:") else None
    tool = base if not (base.source or "").startswith("ai:") else other
    return Finding(
        severity=keep.severity, file=keep.file, line=keep.line,
        issue=(tool.issue if tool and not (tool.source or "").startswith("ai:") else keep.issue),
        explanation=(ai.explanation if ai and ai.explanation else keep.explanation or extra.explanation),
        suggested_fix=(ai.suggested_fix if ai and ai.suggested_fix else keep.suggested_fix or extra.suggested_fix),
        confidence=max([c for c in (base.confidence, other.confidence) if c is not None], default=None),
        source="+".join(sources), rule_id=keep.rule_id or extra.rule_id)


def deduplicate(findings: list[Finding]) -> list[Finding]:
    merged: list[Finding] = []
    for f in findings:
        for i, m in enumerate(merged):
            if _similar(m, f):
                merged[i] = _merge(m, f)
                break
        else:
            merged.append(f)
    return rank(merged)


def rank(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (SEVERITY_RANK.get(f.severity, 9), f.line if f.line is not None else 10**9,
                                           -(f.confidence or 0)))
