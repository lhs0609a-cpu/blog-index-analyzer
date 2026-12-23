"""사용자의 현재 플랜 한도 — 사용자가 화면에 없는 백그라운드 작업에서 쓴다."""
import logging
from typing import Dict

from database.subscription_db import PLAN_LIMITS, PlanType, get_user_subscription

logger = logging.getLogger(__name__)


def plan_for_user(user_id: int) -> PlanType:
    """관리자는 비즈니스, 구독을 못 읽으면 무료(routers/post_watch 와 같은 규칙)."""
    try:
        from database.user_db import get_user_db
        user = get_user_db().get_user_by_id(user_id)
        if user and user.get("is_admin"):
            return PlanType.BUSINESS
        sub = get_user_subscription(user_id) or {}
        return PlanType(sub.get("plan_type") or "free")
    except Exception as e:
        logger.warning(f"[plan] user={user_id} 플랜 조회 실패, 무료로 처리: {e}")
        return PlanType.FREE


def limits_for_user(user_id: int) -> Dict:
    return PLAN_LIMITS[plan_for_user(user_id)]
