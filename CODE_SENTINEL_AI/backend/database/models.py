"""CRUD operations (parameterised SQL only)."""
from pathlib import Path
from typing import Optional

from backend.database.db import get_conn
from backend.schemas import SEVERITIES, Finding

STATUSES = ("pending", "completed", "failed")


def create_review(db: Path, file_name: str, language: str | None = None,
                  repository: str | None = None, pr_number: int | None = None,
                  head_sha: str | None = None) -> int:
    with get_conn(db) as c:
        cur = c.execute(
            "INSERT INTO sentinel_reviews (repository, file_name, language, pr_number, head_sha) "
            "VALUES (?,?,?,?,?)", (repository, file_name, language, pr_number, head_sha))
        return cur.lastrowid


def set_review_status(db: Path, review_id: int, status: str, summary: str | None = None) -> None:
    if status not in STATUSES:
        raise ValueError(f"Invalid status: {status}")
    with get_conn(db) as c:
        c.execute("UPDATE sentinel_reviews SET status=?, summary=COALESCE(?, summary) WHERE id=?",
                  (status, summary, review_id))


def add_finding(db: Path, review_id: int, f: Finding) -> int:
    if f.severity not in SEVERITIES:
        raise ValueError(f"Invalid severity: {f.severity}")
    if f.confidence is not None and not 0 <= f.confidence <= 1:
        raise ValueError("confidence must be between 0 and 1")
    fv = None if f.fix_validated is None else int(f.fix_validated)
    with get_conn(db) as c:
        cur = c.execute(
            """INSERT INTO sentinel_findings
               (review_id, severity, line, issue, explanation, suggested_fix, confidence, source,
                rule_id, fix_validated, validation_note)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (review_id, f.severity, f.line, f.issue, f.explanation, f.suggested_fix,
             f.confidence, f.source, f.rule_id, fv, f.validation_note))
        return cur.lastrowid


def mark_fixed(db: Path, finding_id: int, fixed: bool = True) -> bool:
    with get_conn(db) as c:
        return c.execute("UPDATE sentinel_findings SET fixed=? WHERE id=?",
                         (1 if fixed else 0, finding_id)).rowcount > 0


def get_review(db: Path, review_id: int) -> dict | None:
    with get_conn(db) as c:
        r = c.execute("SELECT * FROM sentinel_reviews WHERE id=?", (review_id,)).fetchone()
        if not r:
            return None
        fs = c.execute("SELECT * FROM sentinel_findings WHERE review_id=? ORDER BY id", (review_id,)).fetchall()
        return {**dict(r), "findings": [dict(x) for x in fs]}


def list_reviews(db: Path, limit: int = 100) -> list[dict]:
    with get_conn(db) as c:
        return [dict(x) for x in c.execute(
            """SELECT r.*, (SELECT COUNT(*) FROM sentinel_findings f WHERE f.review_id=r.id) AS finding_count
               FROM sentinel_reviews r ORDER BY r.id DESC LIMIT ?""", (limit,))]


def search_findings(db: Path, severity: Optional[str] = None, text: Optional[str] = None,
                    fixed: Optional[bool] = None, limit: int = 500) -> list[dict]:
    q = ("SELECT f.*, r.file_name, r.repository, r.language FROM sentinel_findings f "
         "JOIN sentinel_reviews r ON r.id=f.review_id WHERE 1=1")
    args: list = []
    if severity:
        q += " AND f.severity=?"; args.append(severity.upper())
    if fixed is not None:
        q += " AND f.fixed=?"; args.append(1 if fixed else 0)
    if text:
        like = f"%{text}%"
        q += " AND (f.issue LIKE ? OR r.file_name LIKE ? OR f.rule_id LIKE ?)"; args += [like, like, like]
    q += (" ORDER BY CASE f.severity WHEN 'CRITICAL' THEN 0 WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 "
          "WHEN 'LOW' THEN 3 ELSE 4 END, f.id DESC LIMIT ?")
    args.append(limit)
    with get_conn(db) as c:
        return [dict(x) for x in c.execute(q, args)]


def delete_review(db: Path, review_id: int) -> bool:
    with get_conn(db) as c:
        return c.execute("DELETE FROM sentinel_reviews WHERE id=?", (review_id,)).rowcount > 0


def get_stats(db: Path) -> dict:
    """Dashboard numbers, computed only from stored rows."""
    with get_conn(db) as c:
        one = lambda q: c.execute(q).fetchone()[0]
        return {
            "files_reviewed": one("SELECT COUNT(*) FROM sentinel_reviews WHERE status='completed'"),
            "total_bugs": one("SELECT COUNT(*) FROM sentinel_findings"),
            "critical": one("SELECT COUNT(*) FROM sentinel_findings WHERE severity='CRITICAL'"),
            "high": one("SELECT COUNT(*) FROM sentinel_findings WHERE severity='HIGH'"),
            "fixed": one("SELECT COUNT(*) FROM sentinel_findings WHERE fixed=1"),
            "unresolved": one("SELECT COUNT(*) FROM sentinel_findings WHERE fixed=0"),
        }


def add_repo(db: Path, full_name: str) -> bool:
    with get_conn(db) as c:
        return c.execute("INSERT OR IGNORE INTO sentinel_repos (full_name) VALUES (?)", (full_name,)).rowcount > 0


def list_repos(db: Path) -> list[dict]:
    with get_conn(db) as c:
        return [dict(x) for x in c.execute("SELECT * FROM sentinel_repos ORDER BY id")]


def remove_repo(db: Path, full_name: str) -> bool:
    with get_conn(db) as c:
        return c.execute("DELETE FROM sentinel_repos WHERE full_name=?", (full_name,)).rowcount > 0
