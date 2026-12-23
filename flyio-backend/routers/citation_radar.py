"""
AI 인용 레이더 API.

스캔은 비회원도 하루 한 번 된다(키워드 검색 한도 공유) — 블로그 주소만 넣고 자기
결과를 먼저 봐야 추적을 살 이유가 생긴다. 추적(자동 재확인·알림)은 유료 플랜이다.
"""
import re
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from database import citation_radar_db as db
from middleware.usage_limit import UsageGate, consume_usage, keyword_search_gate
from routers.auth_deps import get_current_user
from services import citation_radar as radar
from services.keyword_verdict import normalize_blog_id
from services.plan_limits import limits_for_user

router = APIRouter(prefix="/api/citation-radar", tags=["AI인용레이더"])

_BLOG_ID = re.compile(r"^[a-z0-9_-]{3,50}$")
_SCAN_POSTS = {"guest": 5, "free": 5, "basic": 10, "pro": 20, "business": 20}
MAX_PENDING_SCANS = 6

db.init_citation_radar_db()


class ScanRequest(BaseModel):
    blog_id: str


class TrackRequest(BaseModel):
    blog_id: str
    keywords: List[str]


def _blog_id(raw: str) -> str:
    blog_id = normalize_blog_id(raw)
    if not _BLOG_ID.match(blog_id):
        raise HTTPException(status_code=400, detail="블로그 주소나 아이디를 확인해주세요")
    return blog_id


def _scan_view(scan: dict) -> dict:
    return {k: scan[k] for k in ("id", "blog_id", "status", "total", "results")}


@router.post("/scan")
async def scan(req: ScanRequest, gate: UsageGate = Depends(keyword_search_gate)):
    from routers.content_lifespan import fetch_blog_posts_via_rss

    blog_id = _blog_id(req.blog_id)
    limit = _SCAN_POSTS.get(gate.plan, 5)
    existing = radar.find_scan(blog_id, limit)
    if existing:
        return _scan_view(existing)
    if radar.pending_scans() >= MAX_PENDING_SCANS:
        raise HTTPException(status_code=503, detail="지금 확인 요청이 많습니다. 잠시 후 다시 시도해주세요")

    posts = await fetch_blog_posts_via_rss(blog_id)
    if not posts:
        raise HTTPException(status_code=404,
                            detail="최근 글을 읽지 못했습니다. 블로그 주소와 공개 설정을 확인해주세요")
    items = radar.keywords_from_posts(posts, limit)
    if not items:
        raise HTTPException(status_code=422, detail="최근 글 제목에서 검색 키워드를 찾지 못했습니다")
    started = radar.start_scan(blog_id, items, limit)
    consume_usage(gate)
    return _scan_view(started)


@router.get("/scan/{scan_id}")
async def scan_result(scan_id: str):
    found = radar.get_scan(scan_id)
    if not found:
        raise HTTPException(status_code=404, detail="결과가 만료되었습니다. 다시 확인해주세요")
    return _scan_view(found)


@router.get("/targets")
def targets(user: dict = Depends(get_current_user)):
    limits = limits_for_user(user["id"])
    limit = limits["citation_radar_keywords"]
    out = []
    for i, t in enumerate(db.list_targets(user["id"])):
        checks = db.get_checks(t["id"], 30)
        last = checks[-1] if checks else None
        out.append({
            "id": t["id"], "blog_id": t["blog_id"], "keyword": t["keyword"],
            "paused": i >= limit,
            "state": ("pending" if not last else "no_answer" if not last["has_answer"]
                      else "cited" if last["cited"] else "not_cited"),
            "last_checked_at": last["checked_at"] if last else None,
            "sources": last["sources"] if last else [],
            "history": [{"at": c["checked_at"], "has_answer": bool(c["has_answer"]),
                         "cited": bool(c["cited"])} for c in checks],
        })
    return {"targets": out, "limit": limit, "every_days": limits["citation_radar_every_days"]}


@router.post("/targets")
async def track(req: TrackRequest, user: dict = Depends(get_current_user)):
    blog_id = _blog_id(req.blog_id)
    limit = limits_for_user(user["id"])["citation_radar_keywords"]
    if limit == 0:
        raise HTTPException(status_code=403, detail={
            "error_code": "PLAN_REQUIRED", "message": "자동 확인과 알림은 베이직부터 이용할 수 있습니다"})
    added = 0
    keywords = list(dict.fromkeys(k.strip() for k in req.keywords if 0 < len(k.strip()) <= 50))[:100]
    # 방금 스캔에서 본 결과가 있으면 첫 기록으로 쓴다 — '확인 대기'로 시작하지 않게
    scanned = radar.scanned_results(blog_id)
    for kw in keywords:
        target_id = db.add_target(user["id"], blog_id, kw, limit)
        if target_id is None:
            continue
        added += 1
        r = scanned.get(kw)
        if r:
            db.record_check(target_id, r["state"] != "no_answer", r["state"] == "cited", r["sources"])
    return {"added": added, "skipped": len(keywords) - added, "limit": limit}


@router.delete("/targets/{target_id}")
def untrack(target_id: int, user: dict = Depends(get_current_user)):
    if not db.remove_target(user["id"], target_id):
        raise HTTPException(status_code=404, detail="추적 중인 키워드가 아닙니다")
    return {"success": True}
