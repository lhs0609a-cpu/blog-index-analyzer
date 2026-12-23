"""
AI 인용 레이더.

1) scan   — 블로그 주소만으로 최근 글 키워드를 뽑아 지금 인용되는지 훑는다.
2) track  — 고른 키워드를 주기적으로 다시 보고, 인용이 빠지거나 새로 생기면 알린다.

인용은 같은 질의에서도 시점마다 흔들린다(services/ai_citation 참고). 그래서 변화는
**연속 두 번** 같은 결과가 나와야 확정하고, AI 답변이 없던 회차와 측정에 실패한
회차는 판단에 쓰지 않는다. 원인은 관측할 수 없으므로 문구에서 추정하지 않는다.
"""
import asyncio
import logging
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from itertools import groupby
from typing import Dict, List, Optional

from database import citation_radar_db as db
from services.ai_citation import ai_citation

logger = logging.getLogger(__name__)

SPACING_S = 1.5                 # SERP 한 번이 1~2MB — 연달아 때리지 않는다
SCAN_KEEP_S = 6 * 3600          # ai_citation 캐시와 같은 수명
TICK_S = 600
TICK_CHECKS = 20                # 한 번에 확인할 최대 키워드(사용자 단위로 넘칠 수 있다)
RETRY_AFTER = timedelta(hours=3)  # 측정 실패 뒤 재시도 간격

_scans: Dict[str, Dict] = {}
_scan_lock = asyncio.Lock()     # 전체에서 한 번에 하나
_tasks: set = set()


# ── 스캔 ────────────────────────────────────────────────────────────────

def keywords_from_posts(posts: List[Dict], limit: int) -> List[Dict]:
    """최근 글마다 가장 구체적인 키워드 하나. [{keyword, post_title}]"""
    from services.keyword_extractor import KeywordExtractor
    ex, out, seen = KeywordExtractor(), [], set()
    for p in posts:
        for kw in reversed(ex.extract(p.get("title") or "")):
            if kw not in seen and len(kw) >= 3:
                seen.add(kw)
                out.append({"keyword": kw, "post_title": p["title"]})
                break
        if len(out) >= limit:
            break
    return out


def find_scan(blog_id: str, limit: int) -> Optional[Dict]:
    """같은 블로그의 최근 스캔. 새로고침이 한도와 SERP 를 또 쓰지 않게 한다."""
    now = time.time()
    for sid in [s for s, v in _scans.items() if now - v["created"] > SCAN_KEEP_S]:
        _scans.pop(sid)
    for s in _scans.values():
        if s["blog_id"] == blog_id and s["limit"] >= limit and s["status"] != "failed":
            return s
    return None


def scanned_results(blog_id: str) -> Dict[str, Dict]:
    """이 블로그를 훑은 모든 스캔의 키워드별 결과 (못 잰 것은 뺀다)."""
    return {r["keyword"]: r for s in _scans.values() if s["blog_id"] == blog_id
            for r in s["results"] if r["state"] != "failed"}


def pending_scans() -> int:
    return sum(1 for s in _scans.values() if s["status"] in ("queued", "running"))


def start_scan(blog_id: str, items: List[Dict], limit: int) -> Dict:
    scan = {"id": uuid.uuid4().hex, "blog_id": blog_id, "limit": limit, "created": time.time(),
            "status": "queued", "total": len(items), "results": []}
    _scans[scan["id"]] = scan
    task = asyncio.create_task(_run_scan(scan, items))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return scan


def get_scan(scan_id: str) -> Optional[Dict]:
    return _scans.get(scan_id)


async def _run_scan(scan: Dict, items: List[Dict]) -> None:
    async with _scan_lock:
        scan["status"] = "running"
        for i, item in enumerate(items):
            if i:
                await asyncio.sleep(SPACING_S)
            r = await ai_citation(item["keyword"], scan["blog_id"])
            scan["results"].append({**item, **summarize(r)})
        # 전부 실패했으면 '인용 0건'이 아니라 실패다
        ok = any(r["state"] != "failed" for r in scan["results"])
        scan["status"] = "done" if ok else "failed"


def summarize(r: Dict) -> Dict:
    """화면이 쓰는 상태 하나로. failed·no_answer 를 not_cited 와 섞지 않는다."""
    if not r.get("ok"):
        return {"state": "failed", "sources": []}
    state = "no_answer" if not r["has_ai_answer"] else "cited" if r["cited"] else "not_cited"
    return {
        "state": state,
        "blog_source_count": r["blog_source_count"],
        "sources": [{k: s[k] for k in ("title", "url", "platform", "blog_id")} for s in r["sources"]],
    }


# ── 추적 ────────────────────────────────────────────────────────────────

def _answered(checks: List[Dict]) -> List[bool]:
    return [bool(c["cited"]) for c in checks if c["has_answer"]]


def detect_change(checks: List[Dict]) -> Optional[str]:
    """'lost' | 'gained' | None. 창이 한 칸씩 밀리므로 같은 변화는 한 번만 걸린다."""
    h = _answered(checks)[-3:]
    if len(h) < 3 or h[1] != h[2] or h[0] == h[1]:
        return None
    return "gained" if h[2] else "lost"


def is_due(target: Dict, checks: List[Dict], every_days: int, now: datetime) -> bool:
    attempted = target.get("attempted_at")
    if attempted and now - _parse(attempted) < RETRY_AFTER:
        return False
    if not checks:
        return True
    h = _answered(checks)
    # 방금 뒤집혔으면 주기를 기다리지 않고 다음 날 확정한다
    days = 1 if len(h) >= 2 and h[-1] != h[-2] else every_days
    return now - _parse(checks[-1]["checked_at"]) >= timedelta(days=days) - timedelta(hours=1)


def _parse(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


async def check_target(target: Dict) -> Optional[str]:
    """한 번 확인하고 기록한다. 확정된 변화가 있으면 돌려준다."""
    r = await ai_citation(target["keyword"], target["blog_id"])
    await asyncio.to_thread(db.record_attempt, target["id"])
    if not r.get("ok"):
        return None
    s = summarize(r)
    await asyncio.to_thread(db.record_check, target["id"], r["has_ai_answer"], r["cited"], s["sources"])
    return detect_change(await asyncio.to_thread(db.get_checks, target["id"], 30))


async def tick() -> Dict:
    from services.plan_limits import limits_for_user
    now, checked, alerted = datetime.now(timezone.utc), 0, 0
    targets = await asyncio.to_thread(db.list_targets)
    targets.sort(key=lambda t: (t["user_id"], t["id"]))
    due_by_user = []
    for user_id, group in groupby(targets, key=lambda t: t["user_id"]):
        limits = limits_for_user(user_id)
        allowed = list(group)[:limits["citation_radar_keywords"]]
        due = [t for t in allowed
               if is_due(t, db.get_checks(t["id"], 30), limits["citation_radar_every_days"], now)]
        if due:
            due_by_user.append((min(t["attempted_at"] or "" for t in due), user_id, due))
    # 가장 오래 못 본 사용자부터 — 앞 번호 사용자가 매번 자리를 다 쓰지 않게
    for _, user_id, due in sorted(due_by_user, key=lambda x: x[:2]):
        if checked >= TICK_CHECKS:
            break
        changes = []
        for t in due:
            change = await check_target(t)
            checked += 1
            if change:
                changes.append((change, t))
            await asyncio.sleep(SPACING_S)
        if changes:
            await _alert(user_id, changes)
            alerted += 1
    return {"checked": checked, "alerted_users": alerted}


async def _alert(user_id: int, changes: List[tuple]) -> None:
    from services.user_alerts import send_alert
    lost = [t for c, t in changes if c == "lost"]
    gained = [t for c, t in changes if c == "gained"]
    lines = [f"'{t['keyword']}' AI 답변 출처에서 빠졌습니다" for t in lost]
    lines += [f"'{t['keyword']}' AI 답변에 새로 인용됐습니다" for t in gained]
    title = " · ".join(filter(None, [f"AI 인용 빠짐 {len(lost)}개" if lost else "",
                                     f"새 인용 {len(gained)}개" if gained else ""]))
    result = await asyncio.to_thread(
        send_alert, user_id, kind="ai_citation", title=title,
        intro="연속 두 번 확인된 변화만 모았습니다.", lines=lines, path="/citation-radar",
        footnote="네이버 AI 브리핑의 출처 목록을 관측한 결과이며, 시점에 따라 다시 바뀔 수 있습니다.")
    logger.warning(f"[radar] user={user_id} lost={len(lost)} gained={len(gained)} delivered={result}")


async def run_loop() -> None:
    if os.environ.get("CITATION_RADAR", "1") == "0":
        logger.warning("[radar] disabled (CITATION_RADAR=0)")
        return
    db.init_citation_radar_db()
    await asyncio.sleep(60)
    while True:
        try:
            result = await tick()
            if result["checked"]:
                logger.warning(f"[radar] {result}")
        except Exception as e:
            logger.exception(f"[radar] tick failed: {e}")
        await asyncio.sleep(TICK_S)
