"""방문자 급락 원인 진단 API. 작업은 판정 워커가 돈다(services/visit_drop)."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from database import near_page_db as db
from routers.auth_deps import get_current_user
from routers.near_page import _blog_id, enqueue
from services.plan_limits import limits_for_user

router = APIRouter(prefix="/api/visit-drop", tags=["방문자급락진단"])


class DropRequest(BaseModel):
    blog_id: str
    span: Literal[7, 30, 90] = 7
    # 평소 하루 방문자. 블스피에 기록이 없는 블로그도 얼마나 줄었는지 잴 수 있게 받는다
    usual: Optional[int] = Field(None, ge=1, le=10_000_000)


def _view(job: dict) -> dict:
    result = job["result"]
    if result:
        result = {k: v for k, v in result.items() if k not in ("posts", "items")}
    return {**{k: job[k] for k in ("id", "blog_id", "status", "created_at", "done_at", "error")},
            "params": job["params"], "result": result}


def _usage(user_id: int) -> dict:
    return {"used": db.used_today(user_id, "drop"), "limit": limits_for_user(user_id)["visit_drop_daily"]}


@router.get("")
def overview(user: dict = Depends(get_current_user)):
    jobs = db.history(user["id"], kinds=("drop",), limit=10)
    return {"jobs": [_view(j) for j in jobs], "usage": _usage(user["id"])}


@router.post("")
async def start(req: DropRequest, user: dict = Depends(get_current_user)):
    blog_id = _blog_id(req.blog_id)
    active = db.active_job(user["id"], "drop")
    if active:
        if active["blog_id"] != blog_id:
            raise HTTPException(status_code=409, detail="다른 블로그를 진단하는 중입니다. 끝난 뒤 다시 시도해주세요")
        return _view(active)
    limits = limits_for_user(user["id"])
    return _view(enqueue(user["id"], blog_id, "drop", None, limits["visit_drop_keywords"],
                         limits["visit_drop_daily"], "진단", {"span": req.span, "usual": req.usual}))


@router.get("/jobs/{job_id}")
def job(job_id: str, user: dict = Depends(get_current_user)):
    found = db.get_job(job_id)
    if not found or found["user_id"] != user["id"] or found["kind"] != "drop":
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다")
    return {**_view(found), "usage": _usage(user["id"])}
