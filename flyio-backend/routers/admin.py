"""
Admin router for user management and system monitoring
"""
from fastapi import APIRouter, HTTPException, Depends, status, Request
from pydantic import BaseModel
from typing import Optional, List
import logging

from config import settings
from database.user_db import get_user_db
from database.usage_db import get_usage_db
from database.admin_audit_db import (
    log_admin_action,
    get_audit_logs,
    get_user_audit_history,
    ACTION_GRANT_PREMIUM,
    ACTION_REVOKE_PREMIUM,
    ACTION_EXTEND_SUBSCRIPTION,
    ACTION_SET_ADMIN
)
from database.subscription_db import (
    get_all_payments_admin,
    get_revenue_stats,
    get_payment_by_id,
    cancel_payment_record,
    get_payment_history
)
from routers.auth import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter()

# Secret key for initial admin setup (use SECRET_KEY from settings)
ADMIN_SETUP_KEY = settings.SECRET_KEY


# Request/Response models
class GrantPremiumRequest(BaseModel):
    user_id: int
    plan: str = 'business'  # free, basic, pro, business
    memo: Optional[str] = None


class RevokePremiumRequest(BaseModel):
    user_id: int


class SetAdminRequest(BaseModel):
    user_id: int
    is_admin: bool


class ExtendSubscriptionRequest(BaseModel):
    user_id: int
    days: int
    memo: Optional[str] = None


class BulkUpgradeRequest(BaseModel):
    user_ids: List[int]
    plan: str = 'pro'
    days: int = 30
    memo: Optional[str] = None


class RefundRequest(BaseModel):
    payment_id: int
    reason: str


class UserResponse(BaseModel):
    id: int
    email: str
    name: Optional[str]
    blog_id: Optional[str]
    plan: str
    is_active: bool
    is_verified: bool
    is_admin: bool
    is_premium_granted: bool
    subscription_expires_at: Optional[str]
    granted_by: Optional[int]
    granted_at: Optional[str]
    memo: Optional[str]
    created_at: str


# Helper function to check admin access
async def require_admin(current_user: dict = Depends(get_current_user)) -> dict:
    """Require admin access"""
    if not current_user.get('is_admin'):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    return current_user


# Pagination 제한 상수
MAX_PAGE_LIMIT = 500

# Admin endpoints
@router.get("/users")
async def get_all_users(
    limit: int = 100,
    offset: int = 0,
    admin: dict = Depends(require_admin)
):
    """Get all users (admin only)"""
    # Pagination 제한 적용
    if limit < 1:
        limit = 100
    if limit > MAX_PAGE_LIMIT:
        limit = MAX_PAGE_LIMIT
    if offset < 0:
        offset = 0

    user_db = get_user_db()
    users = user_db.get_all_users(limit=limit, offset=offset)
    total = user_db.get_users_count()

    return {
        "users": users,
        "total": total,
        "limit": limit,
        "offset": offset
    }


@router.get("/users/search")
async def search_users(
    q: str,
    admin: dict = Depends(require_admin)
):
    """Search users by email or name (admin only)"""
    user_db = get_user_db()
    users = user_db.search_users(q)
    return {"users": users, "count": len(users)}


def _premium_users_with_paid() -> list:
    """
    프리미엄 = 관리자 부여(users) ∪ 유효한 유료 구독(subscriptions).

    결제 성공은 subscriptions 에만 기록되고 users.plan 은 'free' 로 남는다.
    users 만 보던 동안 실제 결제자는 한 번도 프리미엄으로 집계되지 않았다.
    """
    from database.subscription_db import get_active_paid_subscriptions

    user_db = get_user_db()
    users = {u["id"]: dict(u) for u in user_db.get_premium_users()}
    try:
        paid = get_active_paid_subscriptions()
    except Exception as e:
        logging.getLogger(__name__).warning(f"[admin] 유료 구독 조회 실패: {e}")
        paid = []
    for s in paid:
        uid = int(s["user_id"])
        exp = s.get("expires_at")
        exp = exp.isoformat() if hasattr(exp, "isoformat") else exp
        if uid in users:
            users[uid]["paid_plan"] = s["plan_type"]
            if not users[uid].get("subscription_expires_at"):
                users[uid]["subscription_expires_at"] = exp
            continue
        u = user_db.get_user_by_id(uid)
        if not u:
            continue
        users[uid] = {
            "id": uid,
            "email": u.get("email"),
            "name": u.get("name"),
            "plan": s["plan_type"],
            "is_premium_granted": bool(u.get("is_premium_granted")),
            "subscription_expires_at": exp,
            "granted_by": None,
            "granted_at": None,
            "memo": "결제",
            "created_at": u.get("created_at"),
            "paid_plan": s["plan_type"],
        }
    return sorted(users.values(), key=lambda x: str(x.get("created_at") or ""), reverse=True)


@router.get("/users/premium")
async def get_premium_users(admin: dict = Depends(require_admin)):
    """Get all premium users (paid or granted) (admin only)"""
    users = _premium_users_with_paid()
    return {"users": users, "count": len(users)}


@router.post("/users/grant-premium")
async def grant_premium_access(
    request: GrantPremiumRequest,
    admin: dict = Depends(require_admin)
):
    """Grant premium access to a user (admin only)"""
    user_db = get_user_db()

    # Check if target user exists
    target_user = user_db.get_user_by_id(request.user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    # Grant premium
    success = user_db.grant_premium(
        user_id=request.user_id,
        admin_id=admin['id'],
        plan=request.plan,
        memo=request.memo
    )

    if success:
        logger.info(f"Admin {admin['email']} granted {request.plan} to user {request.user_id}")

        # Audit log
        log_admin_action(
            admin_id=admin['id'],
            admin_email=admin['email'],
            action_type=ACTION_GRANT_PREMIUM,
            target_user_id=request.user_id,
            target_email=target_user['email'],
            details={"plan": request.plan, "memo": request.memo}
        )

        updated_user = user_db.get_user_by_id(request.user_id)
        updated_user.pop('hashed_password', None)
        return {
            "message": "Premium access granted",
            "user": updated_user
        }

    raise HTTPException(status_code=500, detail="Failed to grant premium")


@router.post("/users/revoke-premium")
async def revoke_premium_access(
    request: RevokePremiumRequest,
    admin: dict = Depends(require_admin)
):
    """Revoke premium access from a user (admin only)"""
    user_db = get_user_db()

    target_user = user_db.get_user_by_id(request.user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    success = user_db.revoke_premium(request.user_id)

    if success:
        logger.info(f"Admin {admin['email']} revoked premium from user {request.user_id}")

        # Audit log
        log_admin_action(
            admin_id=admin['id'],
            admin_email=admin['email'],
            action_type=ACTION_REVOKE_PREMIUM,
            target_user_id=request.user_id,
            target_email=target_user['email'],
            details={"previous_plan": target_user.get('plan')}
        )

        updated_user = user_db.get_user_by_id(request.user_id)
        updated_user.pop('hashed_password', None)
        return {
            "message": "Premium access revoked",
            "user": updated_user
        }

    raise HTTPException(status_code=500, detail="Failed to revoke premium")


@router.post("/users/set-admin")
async def set_admin_status(
    request: SetAdminRequest,
    admin: dict = Depends(require_admin)
):
    """Set admin status for a user (admin only)"""
    user_db = get_user_db()

    # Prevent self-demotion
    if request.user_id == admin['id'] and not request.is_admin:
        raise HTTPException(status_code=400, detail="Cannot remove your own admin status")

    target_user = user_db.get_user_by_id(request.user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    success = user_db.set_admin(request.user_id, request.is_admin)

    if success:
        logger.info(f"Admin {admin['email']} set admin={request.is_admin} for user {request.user_id}")

        # Audit log
        log_admin_action(
            admin_id=admin['id'],
            admin_email=admin['email'],
            action_type=ACTION_SET_ADMIN,
            target_user_id=request.user_id,
            target_email=target_user['email'],
            details={"is_admin": request.is_admin}
        )

        return {"message": f"Admin status set to {request.is_admin}"}

    raise HTTPException(status_code=500, detail="Failed to update admin status")


@router.get("/usage/stats")
async def get_usage_stats(admin: dict = Depends(require_admin)):
    """Get usage statistics (admin only)"""
    usage_db = get_usage_db()
    stats = usage_db.get_usage_stats()
    return stats


@router.get("/stats/overview")
async def get_admin_overview(admin: dict = Depends(require_admin)):
    """
    관리자 대시보드 '개요' 탭이 그리는 **전부**를 한 번에 돌려준다.

    개요 화면은 이 응답만 기다린다. 예전엔 개요를 띄우려고 5개 엔드포인트를 동시에
    쏘고 그중 하나라도 늦으면 스피너가 계속 돌았는데, 그 5개 중 users/with-usage 와
    users/expiring 은 개요가 **한 글자도 그리지 않는** 데이터였다. 백엔드가 크론
    경합으로 수십 초 멈추는 순간이 있어서, 기다리는 요청 수를 줄이는 것 자체가
    화면이 뜰 확률을 올린다.

    health 도 같이 싣는다 — 개요의 '서버 상태' 카드가 쓰는 값이라 별도 왕복이
    필요 없다.
    """
    user_db = get_user_db()
    usage_db = get_usage_db()

    total_users = user_db.get_users_count()
    # 개수만 쓰는데 전체 행을 끌어오고 있었다(프리미엄 전원 + 모든 칼럼).
    # 결제자는 subscriptions 에만 있다 — users 만 세면 관리자 부여분만 잡힌다.
    premium_count = len(_premium_users_with_paid())
    usage_stats = usage_db.get_usage_stats()
    subscription_stats = user_db.get_subscription_stats()

    return {
        "users": {
            "total": total_users,
            "premium": premium_count
        },
        "usage": usage_stats,
        "limits": usage_db.DAILY_LIMITS,
        "subscription": subscription_stats,
        "health": _collect_health_status()
    }


@router.get("/stats/subscription")
async def get_subscription_stats(admin: dict = Depends(require_admin)):
    """Get subscription statistics (admin only)"""
    user_db = get_user_db()
    stats = user_db.get_subscription_stats()
    return stats


@router.get("/users/expiring")
async def get_expiring_users(
    days: int = 7,
    admin: dict = Depends(require_admin)
):
    """Get users whose subscription expires within N days (admin only)"""
    try:
        user_db = get_user_db()
        usage_db = get_usage_db()

        users = user_db.get_expiring_users(days=days)
        usage_by_id = usage_db.get_users_usage_bulk(users)

        # Add remaining days and usage for each user - with proper serialization
        from datetime import datetime
        now = datetime.now()

        serialized_users = []
        for user in users:
            try:
                expires_at = user.get('subscription_expires_at')
                remaining_days = None
                if expires_at:
                    try:
                        expiry = datetime.fromisoformat(expires_at.replace('Z', '+00:00').replace('+00:00', ''))
                        remaining_days = max(0, (expiry - now).days)
                    except:
                        remaining_days = None

                usage = usage_by_id.get(user['id'], {})
                usage_today = usage.get('count', 0)
                usage_limit = usage.get('limit', 0)

                serialized_user = {
                    "id": user.get('id'),
                    "email": user.get('email'),
                    "name": user.get('name'),
                    "plan": user.get('plan', 'free'),
                    "is_premium_granted": bool(user.get('is_premium_granted', False)),
                    "subscription_expires_at": str(user.get('subscription_expires_at')) if user.get('subscription_expires_at') else None,
                    "granted_by": user.get('granted_by'),
                    "memo": user.get('memo'),
                    "created_at": str(user.get('created_at', '')),
                    "remaining_days": remaining_days,
                    "usage_today": usage_today,
                    "usage_limit": usage_limit
                }
                serialized_users.append(serialized_user)
            except Exception as e:
                logger.error(f"Error serializing expiring user {user.get('id')}: {e}")
                import traceback
                logger.error(traceback.format_exc())

        return {"users": serialized_users, "count": len(serialized_users), "days": days}
    except Exception as e:
        logger.error(f"Error in get_expiring_users: {e}")
        import traceback
        logger.error(traceback.format_exc())
        # 내부 오류 정보를 클라이언트에 노출하지 않음
        raise HTTPException(status_code=500, detail="사용자 목록을 불러오는 중 오류가 발생했습니다")


@router.get("/users/with-usage")
async def get_users_with_usage(
    limit: int = 100,
    offset: int = 0,
    admin: dict = Depends(require_admin)
):
    """Get all users with remaining days and today's usage (admin only)"""
    # Pagination 제한 적용
    limit = max(1, min(limit, MAX_PAGE_LIMIT))
    offset = max(0, offset)

    try:
        user_db = get_user_db()
        usage_db = get_usage_db()

        users = user_db.get_all_users_with_usage(limit=limit, offset=offset)
        total = user_db.get_users_count()

        # 사용량은 쿼리 한 번으로 통째로. 사용자당 조회는 커넥션을 인원수만큼 열어
        # 목록 응답시간이 사용자 수에 정비례해 자랐다(실측 ~1ms/명).
        usage_by_id = usage_db.get_users_usage_bulk(users)

        # 사용자별 logger.info 는 없앴다 — 50명이면 요청 하나가 로그 150줄을 쓰는데
        # 그 줄마다 회원 이메일이 들어간다. 30초 자동갱신과 맞물려 로그 파이프가
        # 분당 300줄씩 개인정보를 뱉고 있었다.
        serialized_users = []
        for user in users:
            try:
                usage = usage_by_id.get(user['id'], {})
                serialized_user = {
                    "id": user.get('id'),
                    "email": user.get('email'),
                    "name": user.get('name'),
                    "blog_id": user.get('blog_id'),
                    "plan": user.get('plan', 'free'),
                    "is_active": bool(user.get('is_active', True)),
                    "is_verified": bool(user.get('is_verified', False)),
                    "is_admin": bool(user.get('is_admin', False)),
                    "is_premium_granted": bool(user.get('is_premium_granted', False)),
                    "subscription_expires_at": str(user.get('subscription_expires_at')) if user.get('subscription_expires_at') else None,
                    "granted_by": user.get('granted_by'),
                    "granted_at": str(user.get('granted_at')) if user.get('granted_at') else None,
                    "memo": user.get('memo'),
                    "created_at": str(user.get('created_at', '')),
                    "remaining_days": user.get('remaining_days'),
                    "usage_today": usage.get('count', 0),
                    "usage_limit": usage.get('limit', 0)
                }
                serialized_users.append(serialized_user)
            except Exception as e:
                logger.error(f"Error processing user {user.get('id')}: {e}")
                import traceback
                logger.error(traceback.format_exc())

        return {
            "users": serialized_users,
            "total": total,
            "limit": limit,
            "offset": offset
        }
    except Exception as e:
        logger.error(f"Error in get_users_with_usage: {e}")
        import traceback
        logger.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))


# Usage check endpoint (for non-admin, check own usage)
@router.get("/usage/check")
async def check_usage(request: Request, current_user: dict = Depends(get_current_user)):
    """Check current user's usage"""
    usage_db = get_usage_db()
    user_db = get_user_db()

    effective_plan = user_db.get_user_effective_plan(current_user['id'])
    usage = usage_db.get_user_usage(current_user['id'], effective_plan)

    return {
        "plan": effective_plan,
        "usage": usage
    }


def _collect_health_status() -> dict:
    """상세 헬스 체크 본문. /health 와 /stats/overview 가 함께 쓴다."""
    from config import settings

    health_status = {
        "status": "healthy",
        "checks": {}
    }

    # 실제 DB 연결 체크
    try:
        from database.sqlite_db import get_sqlite_client
        client = get_sqlite_client()
        client.execute_query("SELECT 1")
        health_status["checks"]["database"] = "connected"
    except Exception as e:
        health_status["checks"]["database"] = f"error: {str(e)}"
        health_status["status"] = "degraded"

    # Learning DB 체크
    #
    # 예전엔 get_learning_statistics() 를 불렀다. 그 함수는 샘플 1,000개를 읽어
    # numpy 로 예측 점수를 전부 다시 계산한다 — 헬스 체크가 아니라 모델 재평가다.
    # 실측(2026-09-23) 으로 이 한 줄이 /api/admin/health 를 639ms 로 만들었고,
    # 같은 값을 쓰는 개요 화면까지 그만큼 늦췄다(다른 집계는 각각 80ms 대).
    # 헬스 체크가 답해야 하는 건 "DB 가 살아 있나" 하나뿐이라 COUNT 로 충분하다.
    try:
        from database.learning_db import get_db
        with get_db() as conn:
            n = conn.execute("SELECT COUNT(*) c FROM learning_samples").fetchone()["c"]
        health_status["checks"]["learning_db"] = f"connected (samples: {n})"
    except Exception as e:
        health_status["checks"]["learning_db"] = f"error: {str(e)}"

    # Redis 체크 (선택적)
    if settings.REDIS_URL:
        try:
            health_status["checks"]["redis"] = "not_configured"
        except Exception as e:
            health_status["checks"]["redis"] = f"error: {str(e)}"
    else:
        health_status["checks"]["redis"] = "not_configured"

    # MongoDB 체크 (선택적)
    health_status["checks"]["mongodb"] = "not_configured"

    return health_status


@router.get("/health")
async def detailed_health_check(admin: dict = Depends(require_admin)):
    """상세 헬스 체크 (admin only)"""
    return _collect_health_status()


@router.get("/system/info")
async def get_system_info(admin: dict = Depends(require_admin)):
    """시스템 정보 (admin only)"""
    import platform
    import sys
    from config import settings

    return {
        "app_name": settings.APP_NAME,
        "version": settings.API_VERSION,
        "environment": settings.APP_ENV,
        "python_version": sys.version,
        "platform": platform.platform()
    }


@router.get("/system/config")
async def get_system_config(admin: dict = Depends(require_admin)):
    """시스템 설정 (admin only)"""
    from config import settings

    return {
        "app_name": settings.APP_NAME,
        "api_version": settings.API_VERSION,
        "environment": settings.APP_ENV,
        "debug_mode": settings.DEBUG,
        "features": {
            "learning_engine": True,
            "related_keywords": True,
            "blog_analysis": True
        }
    }


# ============ Subscription Management ============

@router.post("/users/extend-subscription")
async def extend_subscription(
    request: ExtendSubscriptionRequest,
    admin: dict = Depends(require_admin)
):
    """Extend user's subscription period (admin only)"""
    user_db = get_user_db()

    target_user = user_db.get_user_by_id(request.user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    result = user_db.extend_subscription(
        user_id=request.user_id,
        days=request.days,
        admin_id=admin['id'],
        memo=request.memo
    )

    if result.get('success'):
        logger.info(f"Admin {admin['email']} extended subscription for user {request.user_id} by {request.days} days")

        # Audit log
        log_admin_action(
            admin_id=admin['id'],
            admin_email=admin['email'],
            action_type=ACTION_EXTEND_SUBSCRIPTION,
            target_user_id=request.user_id,
            target_email=target_user['email'],
            details={
                "days": request.days,
                "old_expiry": result.get('old_expiry'),
                "new_expiry": result.get('new_expiry'),
                "memo": request.memo
            }
        )

        return result

    raise HTTPException(status_code=500, detail=result.get('error', 'Failed to extend subscription'))


@router.get("/users/{user_id}/detail")
async def get_user_full_detail(
    user_id: int,
    admin: dict = Depends(require_admin)
):
    """Get detailed user information with usage stats (admin only)"""
    user_db = get_user_db()
    usage_db = get_usage_db()

    user = user_db.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # Remove password hash
    user.pop('hashed_password', None)

    # Get granter email if granted
    granter_email = None
    if user.get('granted_by'):
        granter = user_db.get_user_by_id(user['granted_by'])
        if granter:
            granter_email = granter.get('email')

    # Get today's usage
    usage_today = usage_db.get_user_usage(user_id)

    # Get audit history for this user
    audit_history = get_user_audit_history(user_id, limit=10)

    return {
        "user": user,
        "granter_email": granter_email,
        "usage_today": usage_today,
        "audit_history": audit_history
    }


# ============ Audit Logs ============

@router.get("/logs")
async def get_admin_logs(
    limit: int = 50,
    offset: int = 0,
    action_type: Optional[str] = None,
    admin: dict = Depends(require_admin)
):
    """Get admin activity logs (admin only)"""
    result = get_audit_logs(
        limit=limit,
        offset=offset,
        action_type=action_type
    )
    return result


# ============ Initial Admin Setup (One-time use) ============

class InitialAdminSetupRequest(BaseModel):
    email: str
    setup_key: str


# Rate limiting for admin setup (simple in-memory, reset on restart)
_admin_setup_attempts: dict = {}
_MAX_SETUP_ATTEMPTS = 5
_LOCKOUT_MINUTES = 30

@router.post("/setup/initial-admin")
async def setup_initial_admin(request: InitialAdminSetupRequest):
    """
    초기 관리자 설정 (SECRET_KEY 필요)
    보안: SECRET_KEY를 알아야만 관리자 설정 가능
    Rate limiting: 5회 실패 시 30분 차단
    """
    from datetime import datetime, timedelta

    # Rate limiting check
    client_key = request.email.lower()
    now = datetime.utcnow()

    if client_key in _admin_setup_attempts:
        attempts, lockout_until = _admin_setup_attempts[client_key]
        if lockout_until and now < lockout_until:
            remaining = int((lockout_until - now).total_seconds() / 60)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many attempts. Try again in {remaining} minutes."
            )
        if lockout_until and now >= lockout_until:
            # Reset after lockout period
            _admin_setup_attempts[client_key] = (0, None)

    # Verify setup key
    if request.setup_key != ADMIN_SETUP_KEY:
        # Track failed attempt
        attempts, _ = _admin_setup_attempts.get(client_key, (0, None))
        attempts += 1
        if attempts >= _MAX_SETUP_ATTEMPTS:
            lockout_until = now + timedelta(minutes=_LOCKOUT_MINUTES)
            _admin_setup_attempts[client_key] = (attempts, lockout_until)
            logger.warning(f"Admin setup locked out for {client_key} until {lockout_until}")
        else:
            _admin_setup_attempts[client_key] = (attempts, None)

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid setup key"
        )

    # Clear attempts on success
    if client_key in _admin_setup_attempts:
        del _admin_setup_attempts[client_key]

    user_db = get_user_db()

    # Find user by email
    user = user_db.get_user_by_email(request.email)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User with email {request.email} not found. Please register first."
        )

    # Check if already admin
    if user.get('is_admin'):
        return {"message": f"User {request.email} is already an admin", "user_id": user['id']}

    # Set admin status
    success = user_db.set_admin(user['id'], True)
    if success:
        logger.info(f"Initial admin setup: {request.email} is now admin")
        return {
            "message": f"Successfully set {request.email} as admin",
            "user_id": user['id'],
            "email": request.email
        }

    raise HTTPException(status_code=500, detail="Failed to set admin status")


# ============ Database Backup & Restore ============

@router.post("/restore-from-backup")
async def restore_database_from_backup(backup_filename: str = "backup_20260205_100515.db"):
    """
    백업 파일에서 데이터베이스 복구 (관리자 없을 때만 작동)
    보안: 기존 관리자가 있으면 require_admin 필요
    """
    import shutil
    import os
    import subprocess

    # 여러 가능한 백업 경로 시도 (Docker 내부 및 호스트 경로)
    possible_paths = [
        f"/data/backups/{backup_filename}",
        f"/app/data/backups/{backup_filename}",
        f"/home/ubuntu/blog-index-analyzer/flyio-backend/data/backups/{backup_filename}",
        f"/root/blog-index-analyzer/flyio-backend/data/backups/{backup_filename}",
        # 호스트 마운트 경로들
        f"/host_data/backups/{backup_filename}",
        f"/mnt/data/backups/{backup_filename}",
    ]

    backup_path = None
    for path in possible_paths:
        if os.path.exists(path):
            backup_path = path
            logger.info(f"Found backup at: {path}")
            break

    db_path = "/data/blog_analyzer.db"

    # 백업 파일 존재 확인
    if not backup_path:
        # 각 디렉토리 내용 확인
        available_info = []
        check_dirs = ["/data/backups", "/app/data/backups", "/host_data/backups"]
        for check_dir in check_dirs:
            try:
                if os.path.exists(check_dir):
                    files = os.listdir(check_dir)
                    db_files = [f for f in files if f.endswith('.db')]
                    available_info.append(f"{check_dir}: {db_files}")
            except Exception as e:
                available_info.append(f"{check_dir}: error - {e}")

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"백업 파일을 찾을 수 없습니다: {backup_filename}. 확인된 경로: {'; '.join(available_info)}. docker cp로 백업 파일을 컨테이너에 복사하세요: docker cp /data/backups/{backup_filename} blog-analyzer-api:/data/backups/"
        )

    # 현재 관리자 확인 (관리자 있으면 차단)
    user_db = get_user_db()
    with user_db.get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM users WHERE is_admin = 1")
        admin_count = cursor.fetchone()[0]

        if admin_count > 0:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="관리자가 이미 존재합니다. SSH에서 직접 복구하세요."
            )

    try:
        # 현재 DB 임시 백업
        temp_backup = db_path + ".temp_before_restore"
        if os.path.exists(db_path):
            shutil.copy2(db_path, temp_backup)

        # 백업에서 복구
        shutil.copy2(backup_path, db_path)

        # 복구된 DB에서 사용자 수 확인
        with user_db.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM users")
            user_count = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM users WHERE is_admin = 1")
            admin_count = cursor.fetchone()[0]

        logger.info(f"Database restored from {backup_filename}: {user_count} users, {admin_count} admins")

        return {
            "message": f"데이터베이스 복구 완료: {backup_filename}",
            "user_count": user_count,
            "admin_count": admin_count
        }

    except Exception as e:
        # 복구 실패 시 원래 DB 복원
        if os.path.exists(temp_backup):
            shutil.copy2(temp_backup, db_path)
        logger.error(f"Database restore failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"데이터베이스 복구 실패: {str(e)}"
        )


@router.get("/list-backups")
async def list_backup_files():
    """백업 파일 목록 조회 (여러 경로 확인)"""
    import os

    # 여러 백업 디렉토리 확인
    backup_dirs = [
        "/data/backups",
        "/app/data/backups",
        "/host_data/backups",
    ]

    all_backups = []
    dir_status = {}

    for backup_dir in backup_dirs:
        if not os.path.exists(backup_dir):
            dir_status[backup_dir] = "not_exists"
            continue

        dir_status[backup_dir] = "exists"
        for f in os.listdir(backup_dir):
            if f.endswith('.db'):
                path = os.path.join(backup_dir, f)
                stat = os.stat(path)
                all_backups.append({
                    "filename": f,
                    "path": path,
                    "dir": backup_dir,
                    "size_mb": round(stat.st_size / 1024 / 1024, 2),
                    "modified": stat.st_mtime
                })

    # 최신순 정렬
    all_backups.sort(key=lambda x: x['modified'], reverse=True)

    # 볼륨 마운트 상태 확인
    volume_mounted = os.path.ismount("/data")

    return {
        "backups": all_backups,
        "directories": dir_status,
        "volume_mounted": volume_mounted,
        "help": "볼륨이 마운트되지 않았다면: docker cp /data/backups/<filename> blog-analyzer-api:/data/backups/"
    }


# ============ Payment Management ============

@router.get("/payments")
async def get_all_payments(
    limit: int = 50,
    offset: int = 0,
    status: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    admin: dict = Depends(require_admin)
):
    """모든 결제 내역 조회 (admin only)"""
    # Pagination 제한 적용
    limit = max(1, min(limit, MAX_PAGE_LIMIT))
    offset = max(0, offset)

    result = get_all_payments_admin(
        limit=limit,
        offset=offset,
        status=status,
        start_date=start_date,
        end_date=end_date
    )

    # 사용자 정보 추가
    user_db = get_user_db()
    payments_with_user = []
    for payment in result['payments']:
        user = user_db.get_user_by_id(payment['user_id'])
        payment['user_email'] = user.get('email') if user else 'Unknown'
        payment['user_name'] = user.get('name') if user else 'Unknown'
        payments_with_user.append(payment)

    result['payments'] = payments_with_user
    return result


@router.get("/stats/revenue")
async def get_revenue_statistics(
    period: str = "30d",
    admin: dict = Depends(require_admin)
):
    """매출 통계 조회 (admin only)"""
    return get_revenue_stats(period=period)


@router.get("/users/{user_id}/payments")
async def get_user_payment_history(
    user_id: int,
    limit: int = 20,
    admin: dict = Depends(require_admin)
):
    """특정 사용자의 결제 내역 조회 (admin only)"""
    # Pagination 제한 적용
    limit = max(1, min(limit, 100))

    user_db = get_user_db()
    user = user_db.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    payments = get_payment_history(user_id, limit=limit)
    return {
        "user_id": user_id,
        "user_email": user.get('email'),
        "payments": payments,
        "count": len(payments)
    }


@router.post("/payments/{payment_id}/refund")
async def refund_payment(
    payment_id: int,
    request: RefundRequest,
    admin: dict = Depends(require_admin)
):
    """결제 환불 처리 (admin only)"""
    import httpx
    import base64

    # 결제 정보 조회
    payment = get_payment_by_id(payment_id)
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")

    if payment['status'] != 'completed':
        raise HTTPException(status_code=400, detail="Only completed payments can be refunded")

    payment_key = payment.get('payment_key')
    if not payment_key:
        raise HTTPException(status_code=400, detail="Payment key not found")

    # 토스페이먼츠 환불 API 호출
    TOSS_SECRET_KEY = getattr(settings, 'TOSS_SECRET_KEY', '')
    if not TOSS_SECRET_KEY:
        raise HTTPException(status_code=500, detail="Payment system not configured")

    encoded_key = base64.b64encode(f"{TOSS_SECRET_KEY}:".encode()).decode()
    headers = {
        "Authorization": f"Basic {encoded_key}",
        "Content-Type": "application/json"
    }

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"https://api.tosspayments.com/v1/payments/{payment_key}/cancel",
                headers=headers,
                json={"cancelReason": request.reason}
            )

            if response.status_code != 200:
                error_data = response.json()
                raise HTTPException(
                    status_code=response.status_code,
                    detail=error_data.get("message", "환불 처리에 실패했습니다")
                )

            # DB 업데이트
            cancel_payment_record(payment_id)

            # 사용자 플랜 다운그레이드
            user_db = get_user_db()
            user_db.revoke_premium(payment['user_id'])

            # 감사 로그
            log_admin_action(
                admin_id=admin['id'],
                admin_email=admin['email'],
                action_type="REFUND_PAYMENT",
                target_user_id=payment['user_id'],
                target_email="",
                details={
                    "payment_id": payment_id,
                    "amount": payment['amount'],
                    "reason": request.reason
                }
            )

            logger.info(f"Admin {admin['email']} refunded payment {payment_id}")

            return {
                "success": True,
                "message": "환불이 완료되었습니다",
                "payment_id": payment_id,
                "refunded_amount": payment['amount']
            }

    except httpx.RequestError as e:
        logger.error(f"Refund request error: {e}")
        raise HTTPException(status_code=500, detail="결제 서버 연결에 실패했습니다")


# ============ Bulk Operations ============

@router.post("/users/bulk-upgrade")
async def bulk_upgrade_users(
    request: BulkUpgradeRequest,
    admin: dict = Depends(require_admin)
):
    """여러 사용자 일괄 플랜 업그레이드 (admin only)"""
    if len(request.user_ids) > 50:
        raise HTTPException(status_code=400, detail="한 번에 최대 50명까지 업그레이드 가능합니다")

    if request.plan not in ['basic', 'pro', 'business']:
        raise HTTPException(status_code=400, detail="유효하지 않은 플랜입니다")

    user_db = get_user_db()
    results = {
        "success": [],
        "failed": []
    }

    for user_id in request.user_ids:
        try:
            user = user_db.get_user_by_id(user_id)
            if not user:
                results['failed'].append({"user_id": user_id, "error": "User not found"})
                continue

            success = user_db.grant_premium(
                user_id=user_id,
                admin_id=admin['id'],
                plan=request.plan,
                memo=request.memo or f"일괄 업그레이드 ({request.days}일)"
            )

            if success:
                # 구독 기간 설정
                if request.days > 0:
                    user_db.extend_subscription(
                        user_id=user_id,
                        days=request.days,
                        admin_id=admin['id'],
                        memo=request.memo
                    )

                results['success'].append({
                    "user_id": user_id,
                    "email": user.get('email'),
                    "plan": request.plan
                })

                # 감사 로그
                log_admin_action(
                    admin_id=admin['id'],
                    admin_email=admin['email'],
                    action_type="BULK_UPGRADE",
                    target_user_id=user_id,
                    target_email=user.get('email', ''),
                    details={
                        "plan": request.plan,
                        "days": request.days,
                        "memo": request.memo
                    }
                )
            else:
                results['failed'].append({"user_id": user_id, "error": "Upgrade failed"})

        except Exception as e:
            logger.error(f"Bulk upgrade error for user {user_id}: {e}")
            results['failed'].append({"user_id": user_id, "error": str(e)})

    logger.info(f"Admin {admin['email']} bulk upgraded {len(results['success'])} users to {request.plan}")

    return {
        "message": f"{len(results['success'])}명 업그레이드 완료, {len(results['failed'])}명 실패",
        "success_count": len(results['success']),
        "failed_count": len(results['failed']),
        "results": results
    }



# ============ Dynamic User Routes (must be at the end to avoid route conflicts) ============

@router.get("/users/{user_id}")
async def get_user_by_id(
    user_id: int,
    admin: dict = Depends(require_admin)
):
    """Get user detail by ID (admin only) - must be defined after all /users/* routes"""
    user_db = get_user_db()
    user = user_db.get_user_by_id(user_id)

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # Remove password hash
    user.pop('hashed_password', None)
    return user


# ============ Blog Percentile Management ============

@router.post("/percentile/reset-seed")
async def reset_percentile_seed_data(admin: dict = Depends(require_admin)):
    """백분위 모집단 정리 (admin only)

    가짜 시드와 구버전(SCORING_VERSION 이전) 점수를 삭제합니다.
    시드 재생성은 하지 않습니다 — 합성 시드가 모든 블로그를 "준최1"로
    떨어뜨린 원인이었습니다. 현재 버전으로 실측된 블로그만 남습니다.
    """
    from database.blog_percentile_db import get_blog_percentile_db

    try:
        db = get_blog_percentile_db()
        result = db.reset_seed_data()
        return {
            "message": "Seed data reset completed",
            "details": result
        }
    except Exception as e:
        logger.error(f"Failed to reset seed data: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/percentile/stats")
async def get_percentile_stats(admin: dict = Depends(require_admin)):
    """백분위 통계 조회 (admin only)"""
    from database.blog_percentile_db import get_blog_percentile_db

    try:
        db = get_blog_percentile_db()
        stats = db.get_stats()

        # 주요 백분위 점수 조회
        percentile_scores = {}
        for p in [50, 75, 90, 95, 99]:
            percentile_scores[f"p{p}"] = db.get_score_for_percentile(p)

        return {
            "stats": stats,
            "percentile_scores": percentile_scores
        }
    except Exception as e:
        logger.error(f"Failed to get percentile stats: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ============ B 검증 → 자동 학습 운영자 대시보드 ============

@router.get("/learning-status")
async def get_learning_status(admin: dict = Depends(require_admin)):
    """카테고리 가중치 자동 학습 시스템 상태.

    - archive 통계 (파일 수, 누적 샘플 수, 최근/최오래된 시점)
    - 학습된 가중치 메타 (카테고리별 n, 학습 시각, ρ)
    - cron 동작 추정 (최근 archive 생성일)
    """
    import json as _json
    from pathlib import Path
    from datetime import datetime as _dt

    backend_root = Path(__file__).resolve().parent.parent
    archive_dir = backend_root / "data" / "correlation_archive"
    learned_path = backend_root / "data" / "learned_category_weights.json"

    # archive 통계
    archive_files = sorted(archive_dir.glob("validation_*.json")) if archive_dir.exists() else []
    archive_stats = {
        "file_count": len(archive_files),
        "oldest_file": archive_files[0].name if archive_files else None,
        "newest_file": archive_files[-1].name if archive_files else None,
        "total_samples": 0,
        "files": [],
    }
    for fp in archive_files[-10:]:  # 최근 10개만 상세
        try:
            data = _json.loads(fp.read_text(encoding="utf-8"))
            n = len(data) if isinstance(data, list) else 0
            archive_stats["files"].append({
                "name": fp.name,
                "n": n,
                "created_at": _dt.fromtimestamp(fp.stat().st_mtime).isoformat(timespec="seconds"),
            })
        except Exception as e:
            archive_stats["files"].append({"name": fp.name, "error": str(e)[:80]})

    # 전체 누적 샘플 수
    for fp in archive_files:
        try:
            data = _json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(data, list):
                archive_stats["total_samples"] += len(data)
        except Exception:
            pass

    # 학습된 가중치
    learned: dict = {"exists": False}
    if learned_path.exists():
        try:
            ld = _json.loads(learned_path.read_text(encoding="utf-8"))
            learned = {
                "exists": True,
                "trained_at": ld.get("trained_at"),
                "total_samples": ld.get("total_samples"),
                "min_n": ld.get("min_n"),
                "categories": [
                    {
                        "category": cat,
                        "n": w.get("_meta", {}).get("n", 0),
                        "rhos": w.get("_meta", {}).get("rhos", {}),
                        "c_rank_weight": w.get("c_rank", {}).get("weight"),
                        "dia_weight": w.get("dia", {}).get("weight"),
                        "c_sub_weights": w.get("c_rank", {}).get("sub_weights", {}),
                        "d_sub_weights": w.get("dia", {}).get("sub_weights", {}),
                    }
                    for cat, w in ld.get("categories", {}).items()
                ],
            }
        except Exception as e:
            learned = {"exists": True, "error": str(e)[:120]}

    # cron 추정 — 마지막 archive 생성일이 24h 이내면 daily cron OK
    last_archive_age_hours = None
    if archive_files:
        last_mtime = archive_files[-1].stat().st_mtime
        last_archive_age_hours = round((_dt.now().timestamp() - last_mtime) / 3600, 1)

    return {
        "archive": archive_stats,
        "learned": learned,
        "cron_health": {
            "last_archive_age_hours": last_archive_age_hours,
            "daily_cron_likely_ok": last_archive_age_hours is not None and last_archive_age_hours < 30,
            "weekly_learning_likely_ok": (
                learned.get("trained_at") is not None and
                learned.get("trained_at", "") > (_dt.now() - __import__("datetime").timedelta(days=10)).isoformat()
            ) if learned.get("exists") else False,
        },
    }


@router.get("/cron-health")
async def get_cron_health(admin: dict = Depends(require_admin)):
    """SERP 측정 cron 작업 상태."""
    from database.rank_tracker_db import get_rank_tracker_db
    db = get_rank_tracker_db()

    with db.get_connection() as conn:
        cursor = conn.cursor()
        # 최근 24h 내 작업
        cursor.execute("""
            SELECT
                COUNT(*) as total,
                SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) as completed,
                SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) as failed,
                SUM(CASE WHEN status = 'running' THEN 1 ELSE 0 END) as running
            FROM rank_check_tasks
            WHERE started_at >= datetime('now', '-24 hours')
        """)
        recent_24h = dict(cursor.fetchone())

        # cron 작업 (task_id LIKE 'cron-%')
        cursor.execute("""
            SELECT task_id, status, started_at, completed_at, error_message, total_keywords
            FROM rank_check_tasks
            WHERE task_id LIKE 'cron-%'
            ORDER BY started_at DESC
            LIMIT 20
        """)
        recent_cron = [dict(r) for r in cursor.fetchall()]

        # 활성 추적 블로그
        cursor.execute("SELECT COUNT(*) as cnt FROM tracked_blogs WHERE is_active = 1")
        active_blogs = cursor.fetchone()["cnt"]

    return {
        "recent_24h": recent_24h,
        "recent_cron_tasks": recent_cron,
        "active_tracked_blogs": active_blogs,
    }
