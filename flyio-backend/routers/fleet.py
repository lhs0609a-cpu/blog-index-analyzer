"""
업체용 — 여러 블로그 자기잠식 진단.

무료 회원에게도 **숫자와 상위 3쌍은 보여 준다.** 769쌍이 겹친다는 사실 자체가
결제 동기이고, 그걸 가리면 팔 근거가 사라진다. 전체 목록·블로그 쌍별 집계·
키워드 전수는 비즈니스(업체용) 플랜에서 연다.

퍼널: fleet_report_view(서버, 열람 시) → fleet_unlock_click(프런트) →
pricing_plan_click → payment_success.
"""
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request

from database.user_blogs_db import get_user_blogs
from routers.auth import get_current_user
from services.fleet_overlap import MAX_BLOGS, overlap_for

router = APIRouter(prefix="/api/fleet", tags=["업체용"])
logger = logging.getLogger(__name__)

FREE_TWINS = 3
FREE_KEYWORDS = 5


def _is_business(user: dict) -> bool:
    if user.get("is_admin"):
        return True
    if user.get("is_premium_granted") and user.get("plan") == "business":
        return True
    try:
        from database.subscription_db import get_user_subscription

        sub = get_user_subscription(int(user["id"])) or {}
        if sub.get("plan_type") != "business" or sub.get("status") != "active":
            return False
        exp = sub.get("expires_at")
        if not exp:
            return False
        exp_dt = exp if isinstance(exp, datetime) else datetime.fromisoformat(str(exp).replace("Z", ""))
        return exp_dt.replace(tzinfo=None) > datetime.now()
    except Exception as e:
        logger.warning(f"[fleet] 플랜 확인 실패: {e}")
        return False


def _track(request: Request, user_id, props: dict) -> None:
    try:
        from database import site_analytics_db as adb

        adb.record_event(
            name="fleet_report_view",
            ip=request.headers.get("fly-client-ip") or (request.client.host if request.client else "unknown"),
            user_agent=request.headers.get("user-agent", ""),
            path="/api/fleet/overlap",
            user_id=str(user_id),
            props=props,
        )
    except Exception as e:
        logger.warning(f"[fleet] 이벤트 기록 실패: {e}")


@router.get("/overlap")
async def get_overlap(
    request: Request,
    refresh: bool = Query(False),
    current_user: dict = Depends(get_current_user),
):
    user_id = int(current_user["id"])
    blog_ids = [b["blog_id"] for b in get_user_blogs(user_id) if b.get("blog_id")]
    if len(blog_ids) < 2:
        return {"eligible": False, "blogs_saved": len(blog_ids)}

    unlocked = _is_business(current_user)
    res = await overlap_for(user_id, blog_ids, refresh=refresh and unlocked)
    twins, shared = res["twins"], res["shared_keywords"]

    _track(request, user_id, {
        "blogs": len(blog_ids),
        "twins": len(twins),
        "locked": not unlocked,
    })

    return {
        "eligible": True,
        "unlocked": unlocked,
        "blogs_saved": len(blog_ids),
        "blogs_checked": res["blogs_checked"],
        "blogs_failed": res["blogs_failed"],
        "blogs_capped": len(blog_ids) > MAX_BLOGS,
        "posts_checked": res["posts_checked"],
        "generated_at": res["generated_at"],
        "twins_total": len(twins),
        "shared_keywords_total": len(shared),
        "pairs_total": len(res["worst_pairs"]),
        "twins": twins[:500] if unlocked else twins[:FREE_TWINS],
        "shared_keywords": shared[:100] if unlocked else shared[:FREE_KEYWORDS],
        "worst_pairs": res["worst_pairs"][:50] if unlocked else [],
    }
