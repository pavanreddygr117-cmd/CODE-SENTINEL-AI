import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.database import models
from backend.database.db import backup_database, init_db
from backend.schemas import Finding


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "t.db"
    init_db(p)
    return p


def test_init_is_idempotent_and_preserves_data(db):
    rid = models.create_review(db, "a.py", "python")
    init_db(db)
    init_db(db)
    assert models.get_review(db, rid)["file_name"] == "a.py"


def test_init_does_not_touch_existing_tables(tmp_path):
    p = tmp_path / "reviews.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE reviews (id INTEGER, note TEXT)")
    c.execute("INSERT INTO reviews VALUES (1,'old')")
    c.commit(); c.close()
    backup = init_db(p, tmp_path / "bk")
    assert backup and backup.exists()
    c = sqlite3.connect(p)
    assert c.execute("SELECT note FROM reviews").fetchall() == [("old",)]
    c.close()


def test_backup_missing_file_returns_none(tmp_path):
    assert backup_database(tmp_path / "nope.db", tmp_path / "bk") is None


def test_crud_and_stats(db):
    rid = models.create_review(db, "x.js", "javascript", "owner/repo")
    f1 = models.add_finding(db, rid, Finding("CRITICAL", "SQL injection", 10, confidence=0.9))
    models.add_finding(db, rid, Finding("HIGH", "Null deref", 20))
    models.add_finding(db, rid, Finding("LOW", "Style", 3))
    models.mark_fixed(db, f1)
    models.set_review_status(db, rid, "completed")
    s = models.get_stats(db)
    assert s == {"files_reviewed": 1, "total_bugs": 3, "critical": 1, "high": 1, "fixed": 1, "unresolved": 2}
    assert len(models.get_review(db, rid)["findings"]) == 3
    assert models.delete_review(db, rid) is True
    assert models.get_stats(db)["total_bugs"] == 0


def test_empty_db_stats_are_zero(db):
    assert set(models.get_stats(db).values()) == {0}


def test_invalid_inputs_rejected(db):
    rid = models.create_review(db, "a.py")
    with pytest.raises(ValueError):
        models.add_finding(db, rid, Finding("SEVERE", "x"))
    with pytest.raises(ValueError):
        models.add_finding(db, rid, Finding("HIGH", "x", confidence=1.5))
    with pytest.raises(ValueError):
        models.set_review_status(db, rid, "weird")


def test_sql_injection_attempt_is_stored_as_text(db):
    rid = models.create_review(db, "a'; DROP TABLE sentinel_reviews;--")
    assert models.get_review(db, rid)["file_name"].startswith("a'")


def test_config_rejects_non_sqlite(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/y")
    with pytest.raises(ValueError):
        config.load_settings()


def test_api(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'api.db').as_posix()}")
    import importlib
    from backend import main
    importlib.reload(main)
    client = TestClient(main.app)
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/api/stats").json()["total_bugs"] == 0
    assert client.get("/api/reviews/999").status_code == 404
    assert client.get("/api/reviews").json() == []
