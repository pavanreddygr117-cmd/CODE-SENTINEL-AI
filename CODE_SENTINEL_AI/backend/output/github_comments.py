"""Formats findings as GitHub pull-request review comments. Fixes are suggested, never applied."""
from backend.schemas import Finding

ICON = {"CRITICAL": "[CRITICAL]", "HIGH": "[HIGH]", "MEDIUM": "[MEDIUM]", "LOW": "[LOW]", "INFO": "[INFO]"}
MAX_COMMENTS = 30


def format_comment(f: Finding) -> str:
    parts = [f"**CODE SENTINEL AI** {ICON.get(f.severity, '')} {f.issue}"]
    if f.explanation:
        parts.append(f"\n{f.explanation}")
    if f.suggested_fix:
        flag = {True: "syntax checked", False: "syntax check failed - double-check this", None: "not verified"}[f.fix_validated]
        parts.append(f"\n<details><summary>Suggested fix ({flag})</summary>\n\n```\n{f.suggested_fix[:1500].replace('```', '` ` `')}\n```\n</details>")
    meta = " | ".join(x for x in (f.source, f.rule_id, f"confidence {f.confidence:.0%}" if f.confidence is not None else None) if x)
    if meta:
        parts.append(f"\n<sub>{meta}</sub>")
    return "\n".join(parts)


def build_review_payload(findings_by_file: dict[str, list[Finding]], visible_lines: dict[str, set[int]],
                         head_sha: str) -> dict:
    """Only findings whose line is visible in the diff become inline comments; the rest go in the summary."""
    comments, unplaced = [], []
    for path, fs in findings_by_file.items():
        for f in fs:
            if f.line and f.line in visible_lines.get(path, set()) and len(comments) < MAX_COMMENTS:
                comments.append({"path": path, "line": f.line, "side": "RIGHT", "body": format_comment(f)})
            else:
                unplaced.append((path, f))
    total = sum(len(v) for v in findings_by_file.values())
    body = (f"**CODE SENTINEL AI** reviewed the changed lines: {total} issue(s) found, {len(comments)} inline comment(s)."
            if total else "**CODE SENTINEL AI** reviewed the changed lines and found no issues.")
    if unplaced:
        body += "\n\nNot attached to a changed line:\n" + "\n".join(
            f"- `{p}`{':' + str(f.line) if f.line else ''} [{f.severity}] {f.issue}" for p, f in unplaced[:20])
    body += "\n\n_Suggestions are AI-generated. Review and test before applying; nothing is changed automatically._"
    return {"commit_id": head_sha, "body": body, "event": "COMMENT", "comments": comments}
