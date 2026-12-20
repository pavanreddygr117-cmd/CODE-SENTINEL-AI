"""JSON and PDF review reports built from stored review data."""
import io
import json
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from backend.schemas import SEVERITY_RANK

PRODUCT = "CODE SENTINEL AI"
TAGLINE = "DETECT. EXPLAIN. FIX. SECURE."
SEV_COLORS = {"CRITICAL": "#B3262D", "HIGH": "#C2570C", "MEDIUM": "#8A6D00", "LOW": "#1F6FA8", "INFO": "#5B6B7B"}


def build_report(reviews: list[dict], project: str = "Code review") -> dict:
    """`reviews` are dicts from models.get_review (each with a 'findings' list)."""
    all_f = [dict(f, file_name=r["file_name"]) for r in reviews for f in r["findings"]]
    all_f.sort(key=lambda f: (SEVERITY_RANK.get(f["severity"], 9), f["file_name"], f.get("line") or 0))
    counts = {s: sum(1 for f in all_f if f["severity"] == s) for s in SEVERITY_RANK}
    repos = sorted({r["repository"] for r in reviews if r.get("repository")})
    return {
        "product": PRODUCT, "project": project,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "repositories": repos,
        "files_analysed": [{"review_id": r["id"], "file": r["file_name"], "language": r.get("language"),
                           "status": r["status"], "summary": r.get("summary"), "reviewed_at": r["created_at"]}
                          for r in reviews],
        "summary": {"total_issues": len(all_f), "by_severity": counts,
                    "fixed": sum(1 for f in all_f if f.get("fixed")), "files": len(reviews)},
        "issues": [{"file": f["file_name"], "line": f.get("line"), "severity": f["severity"], "issue": f["issue"],
                    "explanation": f.get("explanation"), "suggested_fix": f.get("suggested_fix"),
                    "confidence": f.get("confidence"), "source": f.get("source"), "rule_id": f.get("rule_id"),
                    "fix_syntax_valid": None if f.get("fix_validated") is None else bool(f["fix_validated"]),
                    "fixed": bool(f.get("fixed"))} for f in all_f],
        "note": "Suggested fixes are AI-generated and must be reviewed and tested by a person before use.",
    }


def report_to_json(report: dict) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False)


def report_to_pdf(report: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (KeepTogether, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)

    ss = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9.5, leading=13)
    small = ParagraphStyle("s", parent=body, fontSize=8.5, textColor=colors.HexColor("#444444"))
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=22, alignment=0, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=13, spaceBefore=12)
    code = ParagraphStyle("c", fontName="Courier", fontSize=8, leading=10, backColor=colors.HexColor("#F2F4F7"),
                          leftIndent=4, rightIndent=4, borderPadding=3)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm, title=f"{PRODUCT} report")
    p = lambda t, st=body: Paragraph(escape(str(t)).replace("\n", "<br/>"), st)
    s = [Paragraph(escape(PRODUCT), h1), p(TAGLINE, small), Spacer(1, 6),
         p(f"Project: {report['project']}"), p(f"Generated: {report['generated_at']}")]
    if report["repositories"]:
        s.append(p("Repositories: " + ", ".join(report["repositories"])))
    sm = report["summary"]
    s += [Paragraph("Summary", h2), p(f"{sm['files']} file(s) analysed, {sm['total_issues']} issue(s) found, {sm['fixed']} marked fixed.")]
    rows = [["Severity", "Count"]] + [[k, str(v)] for k, v in sm["by_severity"].items()]
    t = Table(rows, colWidths=[40 * mm, 25 * mm], hAlign="LEFT")
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1B2A3A")),
                           ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, -1), 9),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#B8C2CC"))]))
    s += [Spacer(1, 4), t, Paragraph("Files analysed", h2)]
    for f in report["files_analysed"]:
        s.append(p(f"{f['file']} ({f['language']}) - {f['summary'] or f['status']}"))
    s.append(Paragraph("Issues", h2))
    if not report["issues"]:
        s.append(p("No issues were reported."))
    for i, it in enumerate(report["issues"], 1):
        col = SEV_COLORS.get(it["severity"], "#333333")
        head = Paragraph(f'<font color="{col}"><b>{escape(it["severity"])}</b></font> &nbsp; '
                         f'{escape(it["file"])}{":" + str(it["line"]) if it["line"] else ""} &nbsp; '
                         f'<b>{escape(it["issue"])}</b>', body)
        block = [head]
        if it["explanation"]:
            block.append(p("Why it matters: " + it["explanation"]))
        meta = [x for x in (it["source"], it["rule_id"],
                            f"confidence {it['confidence']:.0%}" if it["confidence"] is not None else None) if x]
        if meta:
            block.append(p(" | ".join(meta), small))
        if it["suggested_fix"]:
            note = {True: "syntax checked", False: "SYNTAX CHECK FAILED", None: "not verified"}[it["fix_syntax_valid"]]
            block += [p(f"Suggested fix ({note}; review before applying):", small),
                      Preformatted(it["suggested_fix"][:1500], code)]
        block.append(Spacer(1, 7))
        s.append(KeepTogether(block))
    s += [Spacer(1, 8), p(report["note"], small)]
    doc.build(s)
    return buf.getvalue()
