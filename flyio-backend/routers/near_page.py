"""
"조금만 고치면 1페이지" API. 회원 전용.

여기서는 작업을 넣고 읽기만 한다. 실행은 판정 워커(services/near_page).
"""
import asyncio
import os
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from database import near_page_db as db
from routers.auth_deps import get_current_user
from services import near_page
from services.keyword_verdict import normalize_blog_id
from services.plan_limits import limits_for_user

router = APIRouter(prefix="/api/near-page", tags=["1페이지근접"])

MAX_PENDING = 20
_BLOG_ID = re.compile(r"^[a-z0-9_-]{3,50}$")
_tasks: set = set()

db.init_near_page_db()


class ScanRequest(BaseModel):
    blog_id: str


class CompareRequest(BaseModel):
    blog_id: str
    keyword: str


def _blog_id(raw: str) -> str:
    blog_id = normalize_blog_id(raw)
    if not _BLOG_ID.match(blog_id):
        raise HTTPException(status_code=400, detail="블로그 주소나 아이디를 확인해주세요")
    return blog_id


def _view(job: dict) -> dict:
    result = job["result"]
    if result:
        result = {k: v for k, v in result.items() if k != "digest"}
    return {**{k: job[k] for k in ("id", "blog_id", "kind", "keyword", "status", "created_at", "done_at", "error")},
            "result": result}


def _usage(user_id: int) -> dict:
    limits = limits_for_user(user_id)
    return {"keywords": limits["near_page_keywords"],
            **{kind: {"used": db.used_today(user_id, kind), "limit": limits[f"near_page_{kind}_daily"]}
               for kind in ("scan", "compare")}}


def enqueue(user_id: int, blog_id: str, kind: str, keyword, size: int, limit: int, name: str, params=None) -> dict:
    if db.pending_count() >= MAX_PENDING:
        raise HTTPException(status_code=503, detail="지금 확인 요청이 많습니다. 몇 분 뒤 다시 시도해주세요")
    job = db.add_job(user_id, blog_id, kind, keyword, size, limit, params)
    if not job:
        raise HTTPException(status_code=403, detail={
            "error_code": "PLAN_REQUIRED", "message": f"오늘 {name} {limit}회를 모두 썼습니다. 자정에 다시 채워집니다"})
    # 로컬 단일 프로세스에는 판정 워커가 없다 (routers/keyword_recommend 와 같은 규칙)
    if os.getenv("SCHEDULERS_DISABLED") != "1":
        task = asyncio.get_running_loop().create_task(near_page.run_pending())
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    return job


def _start(user_id: int, blog_id: str, kind: str, keyword: str = None) -> dict:
    limits = limits_for_user(user_id)
    return _view(enqueue(user_id, blog_id, kind, keyword, limits["near_page_keywords"],
                         limits[f"near_page_{kind}_daily"], "글 찾기" if kind == "scan" else "비교"))


@router.get("")
def overview(user: dict = Depends(get_current_user)):
    """마지막 찾기 결과와 그 블로그의 키워드별 최근 비교."""
    jobs = db.history(user["id"], kinds=("scan", "compare"))
    scan = next((j for j in jobs if j["kind"] == "scan"), None)
    compares = {}
    for j in jobs:
        if j["kind"] == "compare":
            compares.setdefault((j["blog_id"], j["keyword"]), j)
    return {"scan": _view(scan) if scan else None,
            "compares": [_view(j) for j in compares.values()][:30],
            "usage": _usage(user["id"])}


@router.post("/scan")
async def scan(req: ScanRequest, user: dict = Depends(get_current_user)):
    blog_id = _blog_id(req.blog_id)
    active = db.active_job(user["id"], "scan")
    if active:
        if active["blog_id"] != blog_id:
            raise HTTPException(status_code=409, detail="다른 블로그를 확인하는 중입니다. 끝난 뒤 다시 시도해주세요")
        return _view(active)
    return _start(user["id"], blog_id, "scan")


@router.post("/compare")
async def compare(req: CompareRequest, user: dict = Depends(get_current_user)):
    blog_id, keyword = _blog_id(req.blog_id), " ".join(req.keyword.split())
    if not 2 <= len(keyword) <= 50:
        raise HTTPException(status_code=400, detail="키워드를 2~50자로 입력해주세요")
    active = db.active_job(user["id"], "compare")
    if active:
        if (active["blog_id"], active["keyword"]) != (blog_id, keyword):
            raise HTTPException(status_code=409, detail="다른 비교가 진행 중입니다. 끝난 뒤 다시 시도해주세요")
        return _view(active)
    return _start(user["id"], blog_id, "compare", keyword)


@router.get("/jobs/{job_id}")
def job(job_id: str, user: dict = Depends(get_current_user)):
    found = db.get_job(job_id)
    if not found or found["user_id"] != user["id"] or found["kind"] == "drop":
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다")
    return {**_view(found), "usage": _usage(user["id"])}
