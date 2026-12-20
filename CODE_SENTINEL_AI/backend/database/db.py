"""SQLite access. Additive only: tables are created if missing, never dropped or altered.
New tables use the `sentinel_` prefix so an existing reviews.db can be pointed at safely."""
import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sentinel_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repository TEXT,
    file_name TEXT NOT NULL,
    language TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE IF NOT EXISTS sentinel_findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    review_id INTEGER NOT NULL REFERENCES sentinel_reviews(id) ON DELETE CASCADE,
    severity TEXT NOT NULL CHECK (severity IN ('CRITICAL','HIGH','MEDIUM','LOW','INFO')),
    line INTEGER,
    issue TEXT NOT NULL,
    explanation TEXT,
    suggested_fix TEXT,
    confidence REAL,
    source TEXT,
    rule_id TEXT,
    fixed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_findings_review ON sentinel_findings(review_id);
CREATE TABLE IF NOT EXISTS sentinel_repos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
"""

# Columns added after Stage 1. Added with ALTER TABLE so existing databases keep their data.
MIGRATIONS = {
    "sentinel_reviews": [("pr_number", "INTEGER"), ("head_sha", "TEXT"), ("summary", "TEXT")],
    "sentinel_findings": [("fix_validated", "INTEGER"), ("validation_note", "TEXT")],
}


def backup_database(db_path: Path, backup_dir: Path) -> Path | None:
    """Copy an existing database file before any modification. Returns backup path or None."""
    if not db_path.exists():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    dest = backup_dir / f"{db_path.stem}_{time.strftime('%Y%m%d_%H%M%S')}{db_path.suffix}"
    shutil.copy2(db_path, dest)
    return dest


@contextmanager
def get_conn(db_path: Path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path, backup_dir: Path | None = None) -> Path | None:
    """Create tables if missing. Backs up an existing DB first. Safe to call repeatedly."""
    backup = backup_database(db_path, backup_dir) if backup_dir else None
    with get_conn(db_path) as conn:
        conn.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():
            have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for name, decl in cols:
                if name not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
    return backup
