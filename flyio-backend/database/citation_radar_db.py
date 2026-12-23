"""AI 인용 레이더 저장소 — 추적 키워드와 확인 이력. 시각은 UTC ISO(초, Z)."""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from database.subscription_db import DATA_DIR

DB_PATH = os.environ.get("CITATION_RADAR_DB_PATH", os.path.join(DATA_DIR, "citation_radar.db"))
KEEP_DAYS = 180

_SCHEMA = """
CREATE TABLE IF NOT EXISTS radar_targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    blog_id TEXT NOT NULL,
    keyword TEXT NOT NULL,
    created_at TEXT NOT NULL,
    attempted_at TEXT,
    UNIQUE(user_id, blog_id, keyword)
);
CREATE TABLE IF NOT EXISTS radar_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_id INTEGER NOT NULL REFERENCES radar_targets(id) ON DELETE CASCADE,
    checked_at TEXT NOT NULL,
    has_answer INTEGER NOT NULL,
    cited INTEGER NOT NULL,
    sources TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_radar_checks ON radar_checks(target_id, id);
"""


def iso(dt: Optional[datetime] = None) -> str:
    return (dt or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextmanager
def _conn():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_citation_radar_db() -> None:
    with _conn() as c:
        c.executescript(_SCHEMA)


def add_target(user_id: int, blog_id: str, keyword: str, limit: int) -> Optional[int]:
    """추가된 id. 이미 있거나 한도가 찼으면 None. 한도 검사와 삽입을 한 문장으로 한다."""
    with _conn() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO radar_targets (user_id, blog_id, keyword, created_at) "
            "SELECT ?, ?, ?, ? WHERE (SELECT COUNT(*) FROM radar_targets WHERE user_id = ?) < ?",
            (user_id, blog_id, keyword, iso(), user_id, limit))
        return cur.lastrowid if cur.rowcount == 1 else None


def remove_target(user_id: int, target_id: int) -> bool:
    with _conn() as c:
        return c.execute("DELETE FROM radar_targets WHERE id = ? AND user_id = ?",
                         (target_id, user_id)).rowcount > 0


def list_targets(user_id: Optional[int] = None) -> List[Dict]:
    """먼저 등록한 순. 한도를 넘긴 것은 뒤에서부터 멈춘다."""
    where, args = ("WHERE user_id = ?", (user_id,)) if user_id is not None else ("", ())
    with _conn() as c:
        return [dict(r) for r in c.execute(f"SELECT * FROM radar_targets {where} ORDER BY id", args)]


def record_attempt(target_id: int) -> None:
    with _conn() as c:
        c.execute("UPDATE radar_targets SET attempted_at = ? WHERE id = ?", (iso(), target_id))


def record_check(target_id: int, has_answer: bool, cited: bool, sources: List[Dict]) -> None:
    old = iso(datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS))
    with _conn() as c:
        c.execute("INSERT INTO radar_checks (target_id, checked_at, has_answer, cited, sources) "
                  "SELECT id, ?, ?, ?, ? FROM radar_targets WHERE id = ?",
                  (iso(), int(has_answer), int(cited), json.dumps(sources, ensure_ascii=False), target_id))
        c.execute("DELETE FROM radar_checks WHERE target_id = ? AND checked_at < ?", (target_id, old))


def get_checks(target_id: int, limit: int = 30) -> List[Dict]:
    """오래된 것부터."""
    with _conn() as c:
        rows = c.execute("SELECT * FROM radar_checks WHERE target_id = ? ORDER BY id DESC LIMIT ?",
                         (target_id, limit)).fetchall()
    return [{**dict(r), "sources": json.loads(r["sources"])} for r in reversed(rows)]
