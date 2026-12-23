"""
내가 이길 수 있는 키워드 추천 API.

여기서는 후보를 골라 판정 큐에 넣고 job_id 를 돌려준다. 결과는 화면이 기존
GET /api/keyword-verdict/deep/{job_id} 로 하나씩 받는다.
회원 전용 — 후보마다 1페이지 블로그 10개를 채점해 비용이 크다.
"""
import asyncio
import os
import time
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from middleware.usage_limit import UsageGate, consume_usage, keyword_search_gate
from routers.auth_deps import get_current_user
from services import keyword_verdict_queue as queue
from services.keyword_recommend import fetch_candidates
from services.keyword_verdict import normalize_blog_id
from services.plan_limits import limits_for_user

router = APIRouter(prefix="/api/keyword-recommend", tags=["키워드추천"])

REUSE_S = 50 * 60       # 판정 결과 보관(1시간)보다 짧게
MAX_QUEUE = 20          # 키워드 하나를 직접 판정하려는 사람의 자리를 남긴다
_recent: Dict[int, Dict] = {}
_starting: set = set()
_tasks: set = set()


class RecommendRequest(BaseModel):
    blog_id: str


async def _run_inline() -> None:
    while job := queue.claim():
        await queue.run_job(job)


@router.post("")
async def recommend(
    req: RecommendRequest,
    user: dict = Depends(get_current_user),
    gate: UsageGate = Depends(keyword_search_gate),
):
    from routers.content_lifespan import fetch_blog_posts_via_rss

    uid, blog_id = user["id"], normalize_blog_id(req.blog_id)
    if not blog_id:
        raise HTTPException(status_code=400, detail="블로그 주소나 아이디를 입력해주세요")

    prev = _recent.get(uid)
    if prev and time.time() - prev["created"] < REUSE_S:
        jobs = [queue.get_job(k["job_id"]) for k in prev["keywords"]]
        running = any(j and j.get("status") in ("queued", "running") for j in jobs)
        # 하나도 판정하지 못한 묶음을 돌려주면 한 시간 가까이 다시 시도할 수 없다
        usable = running or any(
            j and (j.get("result") or {}).get("verdict") not in (None, "unknown") for j in jobs)
        if prev["blog_id"] == blog_id and usable:
            return prev
        if running:
            raise HTTPException(status_code=409, detail="다른 블로그의 추천이 아직 진행 중입니다. 끝난 뒤 다시 시도해주세요")
    if uid in _starting:
        raise HTTPException(status_code=409, detail="이미 추천을 준비하고 있습니다")

    _starting.add(uid)
    try:
        count = limits_for_user(uid)["keyword_recommend_count"]
        posts = await fetch_blog_posts_via_rss(blog_id)
        if not posts:
            raise HTTPException(status_code=404,
                                detail="최근 글을 읽지 못했습니다. 블로그 주소와 공개 설정을 확인해주세요")
        try:
            candidates = await fetch_candidates(posts, count)
        except RuntimeError:
            raise HTTPException(status_code=503, detail="검색량을 가져오지 못했습니다. 잠시 후 다시 시도해주세요")
        if not candidates:
            raise HTTPException(status_code=422,
                                detail="최근 글 주제에서 검색 수요가 확인되는 후보를 찾지 못했습니다")

        pending = sum(1 for j in queue._all_jobs() if j.get("status") in ("queued", "running"))
        if pending + len(candidates) > MAX_QUEUE:
            raise HTTPException(status_code=503, detail="지금 판정 요청이 많습니다. 몇 분 뒤 다시 시도해주세요")
        keywords = []
        for c in candidates:
            q = queue.enqueue(blog_id, c["keyword"], uid)
            if q.get("queued"):
                keywords.append({**c, "job_id": q["job_id"]})
        if not keywords:
            raise HTTPException(status_code=503, detail="판정을 시작하지 못했습니다. 잠시 후 다시 시도해주세요")

        run = {"blog_id": blog_id, "created": time.time(), "keywords": keywords}
        _recent[uid] = run
        consume_usage(gate)
    finally:
        _starting.discard(uid)

    # 로컬 단일 프로세스에는 판정 워커가 없다 (routers/keyword_verdict 와 같은 규칙)
    if os.getenv("SCHEDULERS_DISABLED") != "1":
        task = asyncio.create_task(_run_inline())
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    return run
