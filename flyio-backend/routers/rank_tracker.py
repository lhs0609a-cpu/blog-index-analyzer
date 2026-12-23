"""
블로그 순위 추적 API 라우터
- 블로그 등록/관리
- 순위 확인 실행
- 결과 조회 및 통계
"""
from fastapi import APIRouter, HTTPException, Query, BackgroundTasks, Depends, Header
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime, timedelta
import os
import json
import uuid
import logging
import asyncio
import io

from database.rank_tracker_db import get_rank_tracker_db
from database.subscription_db import get_user_subscription, PLAN_LIMITS, PlanType
from routers.auth_deps import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter()


def own_user_id(
    user_id: int = Query(..., description="사용자 ID"),
    current_user: dict = Depends(get_current_user),
) -> int:
    """주소의 user_id 는 본인 것만. 예전에는 번호만 알면 남의 블로그를 보고 지울 수 있었다."""
    if current_user["id"] != user_id:
        raise HTTPException(status_code=403, detail="본인의 정보만 볼 수 있습니다")
    return user_id


def _own_task(task_id: str, current_user: dict) -> dict:
    task = get_rank_tracker_db().get_task_status(task_id)
    if not task or task["user_id"] != current_user["id"]:
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없습니다.")
    return task


def _require_own_post(post: Optional[dict], user_id: int) -> None:
    blog = post and get_rank_tracker_db().get_tracked_blog_by_id(post["tracked_blog_id"])
    if not blog or blog["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="포스팅을 찾을 수 없습니다.")


# ============ Pydantic 모델 ============

class BlogRegisterRequest(BaseModel):
    blog_id: str


class RankCheckRequest(BaseModel):
    max_posts: int = 50
    force_refresh: bool = False


class KeywordAddRequest(BaseModel):
    post_id: int
    keyword: str
    priority: int = 1


class TrackedBlogResponse(BaseModel):
    id: int
    blog_id: str
    blog_name: Optional[str]
    is_active: bool
    last_checked_at: Optional[str]
    created_at: str
    posts_count: Optional[int] = 0


class RankResultItem(BaseModel):
    keyword_id: int
    keyword: str
    post_title: str
    post_url: str
    rank_blog_tab: Optional[int]
    rank_view_tab: Optional[int]
    blog_classification: str
    view_classification: str
    checked_at: Optional[str]


class StatisticsResponse(BaseModel):
    total_keywords: int
    blog_tab: dict
    view_tab: dict


# ============ 헬퍼 함수 ============

def classify_rank(rank: Optional[int]) -> str:
    """순위 분류"""
    if rank is None:
        return "노출안됨"
    elif 1 <= rank <= 3:
        return "상위권"
    elif 4 <= rank <= 7:
        return "중위권"
    elif 8 <= rank <= 10:
        return "하위권"
    return "노출안됨"


def check_plan_limit(user_id: int, limit_type: str) -> dict:
    """플랜 제한 확인 (관리자는 business 플랜)"""
    # 관리자 체크
    try:
        from database.user_db import get_user_db
        user_db = get_user_db()
        user = user_db.get_user_by_id(user_id)
        if user and user.get('is_admin'):
            limits = PLAN_LIMITS[PlanType.BUSINESS]
            limit_value = limits.get(limit_type, -1)
            return {
                "limit": limit_value,
                "plan_type": "business",
                "is_unlimited": limit_value == -1
            }
    except Exception:
        pass

    subscription = get_user_subscription(user_id)
    if not subscription:
        # 기본 무료 플랜
        limits = PLAN_LIMITS[PlanType.FREE]
    else:
        plan_type = PlanType(subscription.get('plan_type', 'free'))
        limits = PLAN_LIMITS.get(plan_type, PLAN_LIMITS[PlanType.FREE])

    limit_value = limits.get(limit_type, 0)
    return {
        "limit": limit_value,
        "plan_type": subscription.get('plan_type', 'free') if subscription else 'free',
        "is_unlimited": limit_value == -1
    }


# ============ 블로그 관리 API ============

@router.get("/blogs")
async def get_tracked_blogs(
    user_id: int = Depends(own_user_id)
):
    """사용자의 추적 블로그 목록 조회"""
    db = get_rank_tracker_db()
    blogs = db.get_tracked_blogs(user_id)

    # 각 블로그의 포스팅 수 추가
    result = []
    for blog in blogs:
        posts = db.get_tracked_posts(blog['id'])
        blog_data = {
            **blog,
            "posts_count": len(posts),
            "created_at": str(blog.get('created_at', '')),
            "last_checked_at": str(blog.get('last_checked_at', '')) if blog.get('last_checked_at') else None
        }
        result.append(blog_data)

    return {"blogs": result, "count": len(result)}


@router.post("/blogs")
async def register_blog(
    request: BlogRegisterRequest,
    user_id: int = Depends(own_user_id)
):
    """추적 블로그 등록"""
    db = get_rank_tracker_db()

    # 플랜 제한 확인
    plan_info = check_plan_limit(user_id, 'rank_tracking_blogs')
    if not plan_info['is_unlimited']:
        current_count = db.count_tracked_blogs(user_id)
        if current_count >= plan_info['limit']:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "plan_limit_exceeded",
                    "message": f"추적 가능한 블로그 수({plan_info['limit']}개)를 초과했습니다.",
                    "current": current_count,
                    "limit": plan_info['limit'],
                    "plan": plan_info['plan_type']
                }
            )

    # 주소를 통째로 붙여넣어도 받는다. 그대로 저장하면 순위 비교가 영영 안 맞는다.
    from services.keyword_verdict import normalize_blog_id
    blog = db.add_tracked_blog(user_id, normalize_blog_id(request.blog_id))

    return {
        "success": True,
        "message": "블로그가 등록되었습니다.",
        "blog": blog
    }


@router.get("/blogs/{blog_id}")
async def get_tracked_blog_detail(
    blog_id: str,
    user_id: int = Depends(own_user_id)
):
    """추적 블로그 상세 정보"""
    db = get_rank_tracker_db()
    blog = db.get_tracked_blog(user_id, blog_id)

    if not blog:
        raise HTTPException(status_code=404, detail="등록된 블로그를 찾을 수 없습니다.")

    posts = db.get_tracked_posts(blog['id'])
    stats = db.get_statistics(blog['id'])

    return {
        "blog": blog,
        "posts_count": len(posts),
        "statistics": stats
    }


@router.delete("/blogs/{blog_id}")
async def delete_tracked_blog(
    blog_id: str,
    user_id: int = Depends(own_user_id)
):
    """추적 블로그 삭제"""
    db = get_rank_tracker_db()
    success = db.delete_tracked_blog(user_id, blog_id)

    if not success:
        raise HTTPException(status_code=404, detail="블로그를 찾을 수 없습니다.")

    return {"success": True, "message": "블로그가 삭제되었습니다."}


# ============ 순위 확인 API ============

@router.post("/check/{blog_id}")
async def start_rank_check(
    blog_id: str,
    request: RankCheckRequest,
    background_tasks: BackgroundTasks,
    user_id: int = Depends(own_user_id)
):
    """순위 확인 시작"""
    db = get_rank_tracker_db()

    # 블로그 확인
    blog = db.get_tracked_blog(user_id, blog_id)
    if not blog:
        raise HTTPException(status_code=404, detail="등록된 블로그를 찾을 수 없습니다.")

    # 이미 실행 중인 작업 확인
    running_task = db.get_user_running_task(user_id)
    if running_task:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "task_already_running",
                "message": "이미 실행 중인 순위 확인 작업이 있습니다.",
                "task_id": running_task['task_id']
            }
        )

    # 일일 제한 확인 (TODO: 오늘 확인 횟수 체크)

    # 작업 생성
    task_id = str(uuid.uuid4())
    db.create_check_task(task_id, user_id, blog['id'])

    # 백그라운드에서 순위 확인 실행
    background_tasks.add_task(
        run_rank_check,
        task_id=task_id,
        tracked_blog_id=blog['id'],
        blog_id=blog_id,
        max_posts=request.max_posts,
        force_refresh=request.force_refresh
    )

    return {
        "success": True,
        "message": "순위 확인이 시작되었습니다.",
        "task_id": task_id
    }


@router.get("/status/{task_id}")
async def get_task_status(task_id: str, current_user: dict = Depends(get_current_user)):
    """작업 진행 상태 조회"""
    task = _own_task(task_id, current_user)

    return {
        "task_id": task['task_id'],
        "status": task['status'],
        "progress": task['progress'],
        "total_keywords": task['total_keywords'],
        "completed_keywords": task['completed_keywords'],
        "current_keyword": task['current_keyword'],
        "error_message": task.get('error_message'),
        "started_at": str(task.get('started_at', '')),
        "completed_at": str(task.get('completed_at', '')) if task.get('completed_at') else None
    }


@router.post("/stop/{task_id}")
async def stop_rank_check(task_id: str, current_user: dict = Depends(get_current_user)):
    """순위 확인 중지 (현재는 상태만 변경)"""
    db = get_rank_tracker_db()
    task = _own_task(task_id, current_user)

    if task['status'] != 'running':
        return {"success": False, "message": "실행 중인 작업이 아닙니다."}

    db.complete_task(task_id, "사용자에 의해 중지됨")

    return {"success": True, "message": "작업이 중지되었습니다."}


# ============ 결과 조회 API ============

@router.get("/results/{blog_id}")
async def get_rank_results(
    blog_id: str,
    user_id: int = Depends(own_user_id)
):
    """순위 결과 조회"""
    db = get_rank_tracker_db()

    blog = db.get_tracked_blog(user_id, blog_id)
    if not blog:
        raise HTTPException(status_code=404, detail="블로그를 찾을 수 없습니다.")

    # 최신 순위 조회
    ranks = db.get_latest_ranks(blog['id'])

    # 결과 포맷팅
    results = []
    for r in ranks:
        results.append({
            "keyword_id": r['keyword_id'],
            "keyword": r['keyword'],
            "post_title": r['post_title'],
            "post_url": r['post_url'],
            "rank_blog_tab": r['rank_blog_tab'],
            "rank_view_tab": r['rank_view_tab'],
            "blog_classification": classify_rank(r['rank_blog_tab']),
            "view_classification": classify_rank(r['rank_view_tab']),
            "checked_at": str(r['checked_at']) if r.get('checked_at') else None
        })

    # 통계
    statistics = db.get_statistics(blog['id'])

    return {
        "blog": {
            "blog_id": blog['blog_id'],
            "blog_name": blog.get('blog_name')
        },
        "results": results,
        "statistics": statistics,
        "last_checked_at": str(blog.get('last_checked_at')) if blog.get('last_checked_at') else None
    }


@router.get("/history/{blog_id}")
async def get_rank_history(
    blog_id: str,
    user_id: int = Depends(own_user_id),
    days: int = Query(30, description="조회 기간 (일)")
):
    """순위 히스토리 조회"""
    db = get_rank_tracker_db()

    blog = db.get_tracked_blog(user_id, blog_id)
    if not blog:
        raise HTTPException(status_code=404, detail="블로그를 찾을 수 없습니다.")

    # 플랜별 히스토리 기간 제한
    plan_info = check_plan_limit(user_id, 'rank_history_days')
    if not plan_info['is_unlimited']:
        days = min(days, plan_info['limit'])

    history = db.get_rank_history(blog['id'], days)

    return {
        "blog_id": blog_id,
        "days": days,
        "history": history
    }


@router.get("/statistics/{blog_id}")
async def get_statistics(
    blog_id: str,
    user_id: int = Depends(own_user_id)
):
    """블로그 순위 통계"""
    db = get_rank_tracker_db()

    blog = db.get_tracked_blog(user_id, blog_id)
    if not blog:
        raise HTTPException(status_code=404, detail="블로그를 찾을 수 없습니다.")

    statistics = db.get_statistics(blog['id'])

    return statistics


# ============ B-2 검증 결과 활용: 노출 유지일수 + 인덱싱 속도 ============

@router.get("/lifecycle/{post_keyword_id}")
async def get_post_lifecycle(post_keyword_id: int, current_user: dict = Depends(get_current_user)):
    """
    포스트-키워드 페어의 SERP lifecycle.

    단일 시점 SERP 순위가 ρ≈0.04로 noisy(B 검증 n=436)임을 발견 후 도입.
    시계열 기반 robust 메트릭으로 전환:
    - 인덱싱 지연 (발행 → 첫 노출)
    - 누적/연속 노출 일수
    - 노출 유지율, 누락 전환 횟수
    """
    db = get_rank_tracker_db()
    _require_own_post(db.get_post_of_keyword(post_keyword_id), current_user["id"])
    return db.get_post_lifecycle(post_keyword_id)


# ============ 관리자 cron 측정 endpoint ============

@router.post("/admin/measure-all")
async def admin_measure_all(
    background_tasks: BackgroundTasks,
    authorization: Optional[str] = Header(None),
    user_id: Optional[int] = Query(None, description="특정 사용자만 측정 (선택)"),
    max_blogs: int = Query(50, description="이번 실행에서 측정할 최대 블로그 수"),
):
    """
    등록된 모든 활성 블로그를 백그라운드로 SERP 측정.

    인증: Authorization: Bearer {CRON_TOKEN}
    환경변수 CRON_TOKEN과 일치해야 호출 가능.

    GitHub Actions cron이 매일 호출하여 시계열 데이터 누적.
    B 검증 결과: 단일 시점 ρ≈0.04, 시계열 데이터로 robust한 lifecycle 메트릭 계산이 목적.
    """
    expected = os.environ.get("CRON_TOKEN", "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="CRON_TOKEN 환경변수가 설정되지 않음. 서버 운영자에게 문의."
        )

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authorization Bearer 토큰 필요")

    provided = authorization.split(" ", 1)[1].strip()
    # 타이밍 공격 방지 — hmac.compare_digest
    import hmac as _hmac
    if not _hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="잘못된 cron 토큰")

    db = get_rank_tracker_db()
    with db.get_connection() as conn:
        cursor = conn.cursor()
        if user_id:
            cursor.execute("""
                SELECT id, user_id, blog_id, blog_name FROM tracked_blogs
                WHERE is_active = 1 AND user_id = ?
                ORDER BY COALESCE(last_checked_at, '') LIMIT ?
            """, (user_id, max_blogs))
        else:
            cursor.execute("""
                SELECT id, user_id, blog_id, blog_name FROM tracked_blogs
                WHERE is_active = 1
                ORDER BY COALESCE(last_checked_at, '') LIMIT ?
            """, (max_blogs,))
        blogs = [dict(r) for r in cursor.fetchall()]

    if not blogs:
        return {"success": True, "queued": 0, "message": "측정할 활성 블로그가 없습니다."}

    # 백그라운드로 각 블로그 측정 작업 큐
    # 진행 중 여부는 **큐에 넣기 전에** 본다. 루프 안에서 보면 방금 넣은 첫 블로그의
    # 작업에 걸려, 블로그가 여러 개인 사용자는 하루에 하나만 측정됐다.
    busy = {uid for uid in {b["user_id"] for b in blogs} if db.get_user_running_task(uid)}
    queued = 0
    for b in blogs:
        if b["user_id"] in busy:
            logger.info(f"User {b['user_id']} already has running task, skipping {b['blog_id']}")
            continue
        task_id = f"cron-{uuid.uuid4().hex[:12]}"
        db.create_check_task(task_id, b["user_id"], b["id"])
        background_tasks.add_task(
            run_rank_check,
            task_id=task_id,
            tracked_blog_id=b["id"],
            blog_id=b["blog_id"],
            max_posts=50,
            force_refresh=True,
        )
        queued += 1

    logger.info(f"[CRON] queued {queued}/{len(blogs)} blog measurements")
    return {
        "success": True,
        "queued": queued,
        "total_active": len(blogs),
        "skipped_running": len(blogs) - queued,
        "timestamp": datetime.now().isoformat(timespec="seconds"),
    }


@router.get("/indexing-stats/{blog_id}")
async def get_blog_indexing_stats(
    blog_id: str,
    user_id: int = Depends(own_user_id)
):
    """
    블로그 전체 인덱싱 통계.

    - 등록한 키워드 중 한 번도 노출 안 된 비율 (저품질/색인 누락 추정)
    - 평균 인덱싱 지연 일수
    - 평균 노출 유지율
    """
    db = get_rank_tracker_db()
    blog = db.get_tracked_blog(user_id, blog_id)
    if not blog:
        raise HTTPException(status_code=404, detail="블로그를 찾을 수 없습니다.")

    stats = db.get_blog_indexing_stats(blog['id'])

    # 정직성 표기 — 검증 결과 명시
    stats["validation_note"] = (
        "이 메트릭은 단일 시점 SERP 순위(ρ≈0.04, n=436)보다 "
        "시계열 기반 robust한 신호입니다. 인덱싱 지연이 길거나 "
        "never_indexed_rate가 높으면 저품질/색인 문제 의심."
    )
    return stats


# ============ 키워드 관리 API ============

@router.post("/keywords")
async def add_keyword(
    request: KeywordAddRequest,
    user_id: int = Depends(own_user_id)
):
    """키워드 수동 추가"""
    db = get_rank_tracker_db()

    # 포스팅 확인
    _require_own_post(db.get_tracked_post_by_id(request.post_id), user_id)

    keyword = db.add_post_keyword(
        request.post_id,
        request.keyword,
        request.priority,
        is_manual=True
    )

    return {
        "success": True,
        "message": "키워드가 추가되었습니다.",
        "keyword": keyword
    }


@router.get("/keywords/{blog_id}")
async def get_keywords(
    blog_id: str,
    user_id: int = Depends(own_user_id)
):
    """블로그의 모든 키워드 조회"""
    db = get_rank_tracker_db()

    blog = db.get_tracked_blog(user_id, blog_id)
    if not blog:
        raise HTTPException(status_code=404, detail="블로그를 찾을 수 없습니다.")

    keywords = db.get_all_keywords_for_blog(blog['id'])

    return {
        "blog_id": blog_id,
        "keywords": keywords,
        "count": len(keywords)
    }


# ============ Excel 내보내기 ============

@router.get("/export/{blog_id}")
async def export_to_excel(
    blog_id: str,
    user_id: int = Depends(own_user_id)
):
    """Excel 파일 내보내기"""
    db = get_rank_tracker_db()

    blog = db.get_tracked_blog(user_id, blog_id)
    if not blog:
        raise HTTPException(status_code=404, detail="블로그를 찾을 수 없습니다.")

    # 플랜 확인 (Excel 내보내기는 Pro 이상, 관리자는 허용)
    try:
        from database.user_db import get_user_db
        udb = get_user_db()
        plan_type = udb.get_user_effective_plan(user_id)
    except Exception:
        subscription = get_user_subscription(user_id)
        plan_type = subscription.get('plan_type', 'free') if subscription else 'free'
    if plan_type in ['free', 'basic']:
        raise HTTPException(
            status_code=403,
            detail={
                "error": "feature_not_available",
                "message": "Excel 내보내기는 프로 플랜 이상에서 사용 가능합니다.",
                "plan": plan_type
            }
        )

    try:
        import pandas as pd
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment, PatternFill

        # 데이터 조회
        ranks = db.get_latest_ranks(blog['id'])
        statistics = db.get_statistics(blog['id'])

        # DataFrame 생성
        results_data = []
        for i, r in enumerate(ranks, 1):
            results_data.append({
                "No": i,
                "포스팅 제목": r['post_title'],
                "URL": r['post_url'],
                "키워드": r['keyword'],
                "블로그탭 순위": r['rank_blog_tab'] if r['rank_blog_tab'] else "-",
                "통합검색 순위": r['rank_view_tab'] if r['rank_view_tab'] else "-",
                "블로그탭 분류": classify_rank(r['rank_blog_tab']),
                "통합검색 분류": classify_rank(r['rank_view_tab']),
                "확인일시": str(r['checked_at']) if r.get('checked_at') else "-"
            })

        df_results = pd.DataFrame(results_data)

        # 통계 데이터
        stats_data = [
            {"항목": "총 키워드", "블로그탭": statistics['total_keywords'], "통합검색": statistics['total_keywords']},
            {"항목": "노출 키워드", "블로그탭": statistics['blog_tab']['exposed_count'], "통합검색": statistics['view_tab']['exposed_count']},
            {"항목": "노출률 (%)", "블로그탭": statistics['blog_tab']['exposure_rate'], "통합검색": statistics['view_tab']['exposure_rate']},
            {"항목": "평균 순위", "블로그탭": statistics['blog_tab']['avg_rank'], "통합검색": statistics['view_tab']['avg_rank']},
            {"항목": "최고 순위", "블로그탭": statistics['blog_tab']['best_rank'] or "-", "통합검색": statistics['view_tab']['best_rank'] or "-"},
            {"항목": "최저 순위", "블로그탭": statistics['blog_tab']['worst_rank'] or "-", "통합검색": statistics['view_tab']['worst_rank'] or "-"},
            {"항목": "상위권 (1~3위)", "블로그탭": statistics['blog_tab']['top3_count'], "통합검색": statistics['view_tab']['top3_count']},
            {"항목": "중위권 (4~7위)", "블로그탭": statistics['blog_tab']['mid_count'], "통합검색": statistics['view_tab']['mid_count']},
            {"항목": "하위권 (8~10위)", "블로그탭": statistics['blog_tab']['low_count'], "통합검색": statistics['view_tab']['low_count']},
        ]
        df_stats = pd.DataFrame(stats_data)

        # Excel 파일 생성
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df_results.to_excel(writer, sheet_name='상세 결과', index=False)
            df_stats.to_excel(writer, sheet_name='요약 통계', index=False)

        output.seek(0)

        filename = f"blog_rank_report_{blog_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

        return StreamingResponse(
            output,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )

    except ImportError:
        raise HTTPException(
            status_code=500,
            detail="Excel 내보내기 기능을 사용할 수 없습니다. (pandas/openpyxl 미설치)"
        )


# ============ 백그라운드 작업 ============

async def run_rank_check(task_id: str, tracked_blog_id: int, blog_id: str,
                        max_posts: int = 50, force_refresh: bool = False):
    """백그라운드에서 순위 확인 실행"""
    db = get_rank_tracker_db()

    try:
        logger.info(f"Starting rank check for blog {blog_id}, task {task_id}")

        # 1. 포스팅 수집 (RSS)
        # 예전 코드는 존재하지 않는 BlogScraper 클래스를 불러 **모든 측정이 여기서 죽었다.**
        from routers.content_lifespan import fetch_blog_posts_via_rss
        from services.post_watch import extract_log_no

        posts = []
        for p in (await fetch_blog_posts_via_rss(blog_id))[:max_posts]:
            log_no = extract_log_no(p["link"])
            if log_no:
                posts.append({
                    "post_id": log_no, "title": p["title"],
                    "url": f"https://blog.naver.com/{blog_id}/{log_no}",
                    "published_date": p["pubDate"].isoformat() if p.get("pubDate") else None,
                })
        if not posts:
            db.complete_task(task_id, "포스팅을 찾을 수 없습니다.")
            return

        logger.info(f"Found {len(posts)} posts for blog {blog_id}")

        # 2. 포스팅 저장 및 키워드 추출
        from services.keyword_extractor import KeywordExtractor
        extractor = KeywordExtractor()

        all_keywords = []
        for post in posts:
            # 포스팅 저장
            saved_post = db.add_tracked_post(
                tracked_blog_id,
                post.get('post_id', ''),
                post.get('title', ''),
                post.get('url', ''),
                post.get('published_date')
            )

            # 키워드 동기화 — 지우고 다시 넣지 않는다(이력이 id 로 묶여 있다)
            keywords = extractor.extract(post.get('title', ''))[:2]
            for kw in db.sync_post_keywords(saved_post['id'], keywords):
                all_keywords.append({**kw, 'post_url': saved_post['url']})

        # 총 키워드 수 업데이트
        total_keywords = len(all_keywords)
        with db.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE rank_check_tasks SET total_keywords = ? WHERE task_id = ?",
                (total_keywords, task_id)
            )

        logger.info(f"Total {total_keywords} keywords to check")

        # 3. 순위 조회
        from services.rank_checker import RankChecker
        checker = RankChecker()
        measured = 0

        for i, kw_data in enumerate(all_keywords):
            db.update_task_progress(task_id, i, kw_data['keyword'])

            try:
                # 블로그탭 순위
                ok, blog_rank = await checker.measure_blog_tab_rank(kw_data['keyword'], blog_id)
                if not ok:
                    # 못 잰 것을 '미노출'로 저장하지 않는다 — 거짓 하락 알림이 된다.
                    await asyncio.sleep(0.5)
                    continue
                measured += 1

                # VIEW탭 순위
                view_rank = await checker.check_view_tab_rank(kw_data['keyword'], kw_data['post_url'])

                # 히스토리 저장
                db.add_rank_history(kw_data['id'], blog_rank, view_rank)

                logger.debug(f"Keyword '{kw_data['keyword']}': blog={blog_rank}, view={view_rank}")

            except Exception as e:
                logger.warning(f"Error checking rank for keyword '{kw_data['keyword']}': {e}")

            # Rate limiting
            await asyncio.sleep(0.5)

        await checker.close()
        if all_keywords and not measured:
            db.complete_task(task_id, "네이버 검색 조회에 실패했습니다. 잠시 후 다시 시도해주세요.")
            return

        # 4. 완료 처리
        db.update_tracked_blog(tracked_blog_id, last_checked_at=datetime.now().isoformat())
        db.complete_task(task_id)

        logger.info(f"Rank check completed for blog {blog_id}")

        # 5. 순위 하락 감지 → 사용자 알림
        try:
            await _send_rank_drop_alert(db, tracked_blog_id, blog_id)
        except Exception as alert_err:
            logger.warning(f"Alert trigger failed for {blog_id}: {alert_err}")

    except Exception as e:
        logger.error(f"Rank check failed for blog {blog_id}: {e}")
        db.complete_task(task_id, str(e))


async def _send_rank_drop_alert(db, tracked_blog_id: int, blog_id: str):
    """이틀 연속 확인된 순위 하락을 모아 한 통으로 보낸다 (rank_alert 플랜만)."""
    from services.plan_limits import limits_for_user
    from services.rank_drop import describe, detect_rank_drops
    from services.user_alerts import send_alert

    blog = db.get_tracked_blog_by_id(tracked_blog_id)
    if not blog or not limits_for_user(blog["user_id"]).get("rank_alert"):
        return
    drops = detect_rank_drops(db.get_daily_ranks(tracked_blog_id))
    if not drops:
        return

    # 같은 날 다시 측정하면 같은 하락이 또 걸린다 — 최근에 보낸 키워드는 뺀다.
    from database.notification_db import get_notification_db
    cutoff = (datetime.utcnow() - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
    sent = set()
    for n in get_notification_db().get_user_notifications(str(blog["user_id"]), limit=50, category="alert"):
        if n["created_at"] >= cutoff and (n.get("data") or {}).get("kind") == "rank_drop":
            sent.update(n["data"].get("keyword_ids") or [])
    drops = [d for d in drops if d["keyword_id"] not in sent]
    if not drops:
        return

    lines = [describe(d) for d in drops[:10]]
    if len(drops) > 10:
        lines.append(f"그 외 {len(drops) - 10}개")
    result = await asyncio.to_thread(
        send_alert, blog["user_id"], kind="rank_drop",
        title=f"순위가 내려간 키워드 {len(drops)}개 — {blog.get('blog_name') or blog_id}",
        intro="이틀 연속 확인된 하락만 모았습니다.",
        lines=lines, path=f"/dashboard/rank-tracker/{blog_id}",
        footnote="네이버 검색 API 상위 10위 기준입니다. 실제 검색 화면의 순서와 다를 수 있습니다.",
        data={"blog_id": blog_id, "keyword_ids": [d["keyword_id"] for d in drops]},
    )
    logger.info(f"[rank-alert] blog={blog_id} drops={len(drops)} delivered={result}")
