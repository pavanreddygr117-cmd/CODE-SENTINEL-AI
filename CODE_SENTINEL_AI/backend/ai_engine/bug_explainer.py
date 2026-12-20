"""Runs the specialised prompts, validates the JSON and converts it to Findings.
Never raises on LLM problems: failures are returned as error strings so static results still ship."""
import json
import re

from backend.ai_engine.llm_client import LLMClient, LLMError
from backend.ai_engine.prompts import DEFAULT_KINDS, SYSTEM, build_user_prompt
from backend.context_builder import ReviewContext
from backend.schemas import SEVERITIES, Finding

MAX_ITEMS_PER_CALL = 30


def extract_json_array(raw: str):
    """Tolerate markdown fences and surrounding prose; return the parsed JSON array or raise ValueError."""
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("["), text.rfind("]")
        if start == -1 or end <= start:
            raise ValueError("no JSON array found")
        data = json.loads(text[start:end + 1])
    if isinstance(data, dict):
        for key in ("findings", "issues", "results"):
            if isinstance(data.get(key), list):
                return data[key]
        raise ValueError("expected a JSON array")
    if not isinstance(data, list):
        raise ValueError("expected a JSON array")
    return data


def validate_item(item, filename: str, total_lines: int, kind: str) -> Finding | None:
    """Return a Finding or None if the item is unusable. Line numbers outside the file are discarded."""
    if not isinstance(item, dict):
        return None
    issue = item.get("issue")
    if not isinstance(issue, str) or not issue.strip():
        return None
    sev = str(item.get("severity", "")).upper()
    if sev not in SEVERITIES:
        return None
    line = item.get("line")
    if isinstance(line, bool) or not isinstance(line, int) or not 1 <= line <= total_lines:
        line = None   # never keep an invented line number
    conf = item.get("confidence")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
        conf = None
    expl, fix = item.get("explanation"), item.get("suggested_fix")
    return Finding(severity=sev, file=filename, line=line, issue=issue.strip()[:500],
                   explanation=expl.strip()[:2000] if isinstance(expl, str) else None,
                   suggested_fix=fix[:4000] if isinstance(fix, str) and fix.strip() else None,
                   confidence=float(conf) if conf is not None else None, source=f"ai:{kind}")


def run_ai_analysis(client: LLMClient, ctx: ReviewContext, kinds=DEFAULT_KINDS) -> tuple[list[Finding], list[str]]:
    findings: list[Finding] = []
    errors: list[str] = []
    rendered = ctx.render()
    for kind in kinds:
        try:
            raw = client.complete(SYSTEM, build_user_prompt(kind, rendered))
        except LLMError as e:
            errors.append(f"AI {kind} analysis failed: {e}")
            if "rejected" in str(e):   # bad key/model: no point trying the other prompts
                break
            continue
        try:
            items = extract_json_array(raw)
        except ValueError as e:
            errors.append(f"AI {kind} analysis returned invalid JSON ({e}).")
            continue
        dropped = 0
        for it in items[:MAX_ITEMS_PER_CALL]:
            f = validate_item(it, ctx.filename, ctx.total_lines, kind)
            if f is None:
                dropped += 1
            else:
                findings.append(f)
        if dropped:
            errors.append(f"AI {kind} analysis: {dropped} malformed item(s) ignored.")
    return findings, errors
