"""1페이지 근접 글 찾기·비교, 방문자 급락 진단 작업 저장소. 시각은 UTC ISO(초, Z).

API 프로세스가 작업을 넣고 판정 워커가 집어 간다(검색결과는 워커의 브라우저로만 읽힌다).
결과를 남겨 두는 이유: 글을 고친 뒤 다시 쟀을 때 이전 순위와 나란히 보여 주기 위해서다.
"""
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from database.subscription_db import DATA_DIR

DB_PATH = os.environ.get("NEAR_PAGE_DB_PATH", os.path.join(DATA_DIR, "near_page.db"))
KEEP_DAYS = 180
MAX_ATTEMPTS = 2
KST = timezone(timedelta(hours=9))

_SCHEMA = """
CREATE TABLE IF NOT EXISTS near_jobs (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    blog_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    keyword TEXT,
    size INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    done_at TEXT,
    result TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS visitor_days (
    blog_id TEXT NOT NULL,
    day TEXT NOT NULL,          -- KST, 하루가 끝난 날만
    count INTEGER NOT NULL,
    PRIMARY KEY (blog_id, day)
);
CREATE INDEX IF NOT EXISTS idx_near_user ON near_jobs(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_near_status ON near_jobs(status, created_at);
"""


def iso(dt: Optional[datetime] = None) -> str:
    return (dt or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _day_start() -> str:
    """한도는 한국 시각 자정에 풀린다."""
    return iso(datetime.now(KST).replace(hour=0, minute=0, second=0).astimezone(timezone.utc))


@contextmanager
def _conn():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _row(r) -> Optional[Dict]:
    return {**dict(r), **{k: json.loads(r[k]) if r[k] else None for k in ("result", "params")}} if r else None


def init_near_page_db() -> None:
    with _conn() as c:
        c.executescript(_SCHEMA)
        # API 와 워커가 동시에 뜨면서 같은 칸을 만들 수 있다
        if "params" not in {r["name"] for r in c.execute("PRAGMA table_info(near_jobs)")}:
            try:
                c.execute("ALTER TABLE near_jobs ADD COLUMN params TEXT")
            except sqlite3.OperationalError as e:
                if "duplicate column" not in str(e):
                    raise


_USED = ("SELECT COUNT(*) FROM near_jobs WHERE user_id = ? AND kind = ? "
         "AND status != 'failed' AND created_at >= ?")


def used_today(user_id: int, kind: str) -> int:
    """실패한 작업은 세지 않는다 — 못 잰 것에 횟수를 물리지 않는다."""
    with _conn() as c:
        return c.execute(_USED, (user_id, kind, _day_start())).fetchone()[0]


def add_job(user_id: int, blog_id: str, kind: str, keyword: Optional[str], size: int,
            daily_limit: int, params: Optional[Dict] = None) -> Optional[Dict]:
    """한도가 찼으면 None. 검사와 삽입을 한 문장으로 해 동시 클릭이 한도를 못 넘게 한다."""
    job_id = uuid.uuid4().hex
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO near_jobs (id, user_id, blog_id, kind, keyword, size, created_at, params) "
            f"SELECT ?, ?, ?, ?, ?, ?, ?, ? WHERE ({_USED}) < ?",
            (job_id, user_id, blog_id, kind, keyword, size, iso(), json.dumps(params) if params else None,
             user_id, kind, _day_start(), daily_limit))
        if cur.rowcount != 1:
            return None
        c.execute("DELETE FROM near_jobs WHERE created_at < ?",
                  (iso(datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)),))
    return get_job(job_id)


def get_job(job_id: str) -> Optional[Dict]:
    with _conn() as c:
        return _row(c.execute("SELECT * FROM near_jobs WHERE id = ?", (job_id,)).fetchone())


def active_job(user_id: int, kind: str) -> Optional[Dict]:
    with _conn() as c:
        return _row(c.execute(
            "SELECT * FROM near_jobs WHERE user_id = ? AND kind = ? AND status IN ('queued','running') "
            "ORDER BY created_at LIMIT 1", (user_id, kind)).fetchone())


def pending_count() -> int:
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM near_jobs WHERE status IN ('queued','running')").fetchone()[0]


def history(user_id: int, blog_id: Optional[str] = None, limit: int = 100, kinds: tuple = ()) -> List[Dict]:
    """실패하지 않은 작업, 최근 것부터."""
    where, args = ("AND blog_id = ?", [blog_id]) if blog_id else ("", [])
    if kinds:
        where, args = f"{where} AND kind IN ({','.join('?' * len(kinds))})", [*args, *kinds]
    with _conn() as c:
        return [_row(r) for r in c.execute(
            f"SELECT * FROM near_jobs WHERE user_id = ? AND status != 'failed' {where} "
            "ORDER BY created_at DESC, rowid DESC LIMIT ?", [user_id, *args, limit])]


def requeue_orphans() -> None:
    """워커 시작 시 호출. 재배포로 끊긴 작업은 한 번 더 하고, 또 끊기면 실패로 끝낸다."""
    with _conn() as c:
        c.execute("UPDATE near_jobs SET status = 'failed', done_at = ?, "
                  "error = '작업이 중단되었습니다. 다시 시도해주세요' "
                  "WHERE status = 'running' AND attempts >= ?", (iso(), MAX_ATTEMPTS))
        c.execute("UPDATE near_jobs SET status = 'queued', result = NULL WHERE status = 'running'")


def claim() -> Optional[Dict]:
    """가장 오래된 대기 작업. 워커는 하나다."""
    with _conn() as c:
        r = c.execute("SELECT id FROM near_jobs WHERE status = 'queued' "
                      "ORDER BY created_at, rowid LIMIT 1").fetchone()
        if not r:
            return None
        c.execute("UPDATE near_jobs SET status = 'running', attempts = attempts + 1 WHERE id = ?", (r["id"],))
    return get_job(r["id"])


def save_result(job_id: str, result: Dict, blog_id: str, done: bool = False) -> None:
    with _conn() as c:
        c.execute("UPDATE near_jobs SET result = ?, blog_id = ?, status = ?, done_at = ? WHERE id = ?",
                  (json.dumps(result, ensure_ascii=False), blog_id,
                   "done" if done else "running", iso() if done else None, job_id))


def fail(job_id: str, message: str) -> None:
    with _conn() as c:
        c.execute("UPDATE near_jobs SET status = 'failed', error = ?, done_at = ? WHERE id = ?",
                  (message, iso(), job_id))


# ── 방문자 ────────────────────────────────────────────────────────

def save_visitor_days(blog_id: str, rows: List[tuple]) -> None:
    with _conn() as c:
        c.executemany("INSERT INTO visitor_days (blog_id, day, count) VALUES (?, ?, ?) "
                      "ON CONFLICT(blog_id, day) DO UPDATE SET count = excluded.count",
                      [(blog_id, day, count) for day, count in rows])


def visitor_days(blog_id: str, days: int = 130) -> Dict[str, int]:
    since = (datetime.now(KST) - timedelta(days=days)).strftime("%Y-%m-%d")
    with _conn() as c:
        return {r["day"]: r["count"] for r in c.execute(
            "SELECT day, count FROM visitor_days WHERE blog_id = ? AND day >= ?", (blog_id, since))}


def recent_blog_ids(days: int = 90) -> List[str]:
    """최근에 방문자 진단을 받은 블로그."""
    with _conn() as c:
        return [r["blog_id"] for r in c.execute(
            "SELECT DISTINCT blog_id FROM near_jobs WHERE kind = 'drop' AND status = 'done' AND created_at >= ?",
            (iso(datetime.now(timezone.utc) - timedelta(days=days)),))]
