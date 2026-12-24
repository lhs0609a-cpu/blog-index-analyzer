"""
FastAPI 메인 애플리케이션
Version: 2.3.1 - Rate limiting + security hardening
"""
import asyncio   # lifespan 의 워치독 기동(asyncio.create_task)에 필요.
                 # 없으면 NameError 가 try/except 로 삼켜져 **워치독이 전부 조용히 죽는다**
                 # (2026-08-13 프로덕션 로그에서 backtest·seed-explode·keyword-verdict
                 #  세 워치독이 모두 "name 'asyncio' is not defined" 로 기동 실패 중이었음).
import os
import time
from collections import defaultdict
from fastapi import FastAPI, APIRouter, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from contextlib import asynccontextmanager
import logging

from config import settings

# 로깅 설정
logging.basicConfig(
    level=logging.INFO if settings.DEBUG else logging.WARNING,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Process group gate — scheduler/cron 분리.
# fly.io 가 process group 이름을 FLY_PROCESS_GROUP env 로 주입한다 (app | worker).
# 로컬/단일 머신은 ROLE 미설정 → "all" 폴백 (기존 동작 유지, backwards compatible).
#
# - app:    사용자 HTTP 만 처리. cron/heavy scheduler 미기동 → /usage 등 즉시 응답.
# - worker: cron/heavy scheduler 만 기동. uvicorn 은 살아있으나 트래픽 안 받음
#           (fly services 는 app group 바인딩).
# - all:    둘 다 (단일 머신 모드, 로컬 dev).
# ─────────────────────────────────────────────────────────────────────────────
PROCESS_GROUP = os.getenv("FLY_PROCESS_GROUP") or os.getenv("ROLE", "all")
# fly.toml 에 [processes] 정의 없는 단일 machine 모드 — http_service.processes=["app"]
# 이라 FLY_PROCESS_GROUP="app" 자동 설정됨. 옛 RUN_SCHEDULERS 가 ("worker","all") 만
# 허용했으나 단일 머신이라 분리 무의미 + scheduler 영구 정지 사고 발생.
# 모든 process 에서 scheduler 기동 — 강제로 SCHEDULERS_DISABLED=1 시에만 끔.
_SCHED_DISABLED = os.getenv("SCHEDULERS_DISABLED") == "1"
RUN_SCHEDULERS = not _SCHED_DISABLED
RUN_API_ONLY = PROCESS_GROUP == "app" and _SCHED_DISABLED
logger_init = logging.getLogger(__name__)
logger_init.warning(
    f"[lifespan] PROCESS_GROUP={PROCESS_GROUP} RUN_SCHEDULERS={RUN_SCHEDULERS}"
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """애플리케이션 라이프사이클 관리"""
    # Startup
    logger.info(f"🚀 {settings.APP_NAME} starting up...")
    logger.info(f"Environment: {settings.APP_ENV}")
    logger.info(f"Debug mode: {settings.DEBUG}")
    logger.warning(f"🎭 Process group: {PROCESS_GROUP} (schedulers={RUN_SCHEDULERS})")

    # 데이터베이스 연결 초기화
    try:
        from database.sqlite_db import initialize_db
        initialize_db()
        logger.info("✅ SQLite database initialized")
    except Exception as e:
        logger.error(f"❌ Failed to initialize database: {e}")

    # Learning DB 초기화
    try:
        from database.learning_db import init_learning_tables
        init_learning_tables()
        logger.info("✅ Learning database tables initialized")
    except Exception as e:
        logger.warning(f"⚠️ Learning tables initialization failed: {e}")

    # Top Posts Analysis DB 초기화
    try:
        from database.top_posts_db import init_top_posts_tables
        init_top_posts_tables()
        logger.info("✅ Top posts analysis tables initialized")
    except Exception as e:
        logger.warning(f"⚠️ Top posts tables initialization failed: {e}")

    # Subscription DB 초기화
    try:
        from database.subscription_db import init_subscription_tables
        init_subscription_tables()
        logger.info("✅ Subscription tables initialized")
    except Exception as e:
        logger.warning(f"⚠️ Subscription tables initialization failed: {e}")

    # User DB 초기화
    try:
        from database.user_db import get_user_db
        get_user_db()  # 초기화 시 자동으로 테이블 생성
        logger.info("✅ User authentication tables initialized")
    except Exception as e:
        logger.warning(f"⚠️ User tables initialization failed: {e}")

    # 관리자 계정 자동 설정 (환경변수에서 읽음)
    try:
        from database.user_db import get_user_db
        from passlib.context import CryptContext
        pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

        user_db = get_user_db()
        admin_email = os.getenv("ADMIN_EMAIL")
        admin_password = os.getenv("ADMIN_PASSWORD")

        # 환경변수가 설정되어 있으면 관리자 생성
        if admin_email and admin_password:
            existing_user = user_db.get_user_by_email(admin_email)
            if existing_user:
                # 기존 사용자를 관리자로 업그레이드
                user_db.set_admin(existing_user["id"], True)
                user_db.update_user(
                    existing_user["id"],
                    hashed_password=pwd_context.hash(admin_password),
                    plan="business",
                    is_premium_granted=1
                )
                logger.info(f"✅ Admin user {admin_email} updated")
            else:
                # 새 관리자 계정 생성
                hashed_password = pwd_context.hash(admin_password)
                user_id = user_db.create_user(
                    email=admin_email,
                    hashed_password=hashed_password,
                    name="관리자"
                )
                user_db.set_admin(user_id, True)
                user_db.update_user(user_id, plan="business", is_premium_granted=1)
                logger.info(f"✅ Admin user {admin_email} created")
        else:
            logger.warning("⚠️ ADMIN_EMAIL or ADMIN_PASSWORD not set. Skipping auto admin creation.")
    except Exception as e:
        logger.warning(f"⚠️ Admin user setup failed: {e}")

    # Usage tracking DB 초기화
    try:
        from database.usage_db import get_usage_db
        get_usage_db()  # 초기화 시 자동으로 테이블 생성
        logger.info("✅ Usage tracking tables initialized")
    except Exception as e:
        logger.warning(f"⚠️ Usage tracking tables initialization failed: {e}")

    # Naver Ad Optimization DB 초기화
    try:
        from database.naver_ad_db import init_naver_ad_tables
        init_naver_ad_tables()
        logger.info("✅ Naver Ad optimization tables initialized")
    except Exception as e:
        logger.warning(f"⚠️ Naver Ad tables initialization failed: {e}")

    # 광고 스냅샷(성과 시계열·엔티티 상태·변경 이력) DB 초기화.
    # naver_ad.db 를 공유하므로 위 초기화 뒤에 와야 한다.
    try:
        from database.ad_snapshot_db import init_ad_snapshot_tables
        init_ad_snapshot_tables()
        logger.info("✅ Ad snapshot tables initialized")
    except Exception as e:
        logger.warning(f"⚠️ Ad snapshot tables initialization failed: {e}")

    # Legal Compliance DB 초기화
    try:
        from database.compliance_db import init_compliance_tables
        init_compliance_tables()
        logger.info("✅ Legal compliance tables initialized")
    except Exception as e:
        logger.warning(f"⚠️ Legal compliance tables initialization failed: {e}")

    # User Blogs DB 초기화
    try:
        from database.user_blogs_db import init_user_blogs_tables
        init_user_blogs_tables()
        logger.info("✅ User blogs tables initialized")
    except Exception as e:
        logger.warning(f"⚠️ User blogs tables initialization failed: {e}")

    # Keyword Analysis DB 초기화
    try:
        from database.keyword_analysis_db import init_keyword_analysis_tables
        init_keyword_analysis_tables()
        logger.info("✅ Keyword analysis tables initialized")
    except Exception as e:
        logger.warning(f"⚠️ Keyword analysis tables initialization failed: {e}")

    # 자동 백업 스케줄러 시작 (2시간마다 - 리소스 절약)
    if RUN_SCHEDULERS:
        try:
            from services.backup_service import backup_scheduler
            backup_scheduler.start()
            logger.info("✅ Backup scheduler started (every 2 hours)")
        except Exception as e:
            logger.warning(f"⚠️ Backup scheduler failed to start: {e}")
    else:
        logger.info("⏭️  Backup scheduler skipped (app process — worker only)")

    # 자동 학습 스케줄러 시작 (비활성화 - 메모리 절약, 필요시 API로 수동 활성화)
    try:
        from services.auto_learning_service import auto_learning_scheduler
        # auto_learning_scheduler.start()  # 메모리 절약을 위해 비활성화
        logger.info("⚠️ Auto learning scheduler DISABLED (memory optimization)")
    except Exception as e:
        logger.warning(f"⚠️ Auto learning scheduler failed to start: {e}")

    # 키워드 풀 스케줄러 — 백엔드 자체 cron (GitHub Actions schedule 신뢰성 낮음)
    if RUN_SCHEDULERS:
        try:
            from services.keyword_pool_scheduler import keyword_pool_scheduler
            keyword_pool_scheduler.start(interval_seconds=300)  # 매 5분 (1 CPU fly 부하 분산)
            logger.info("✅ Keyword pool scheduler started (every 5 min, balanced load)")
        except Exception as e:
            logger.warning(f"⚠️ Keyword pool scheduler failed to start: {e}")

    # 1위 가능 키워드 캐시 DB (모든 프로세스 — API 는 읽고, worker 는 채운다)
    try:
        from database.winner_keyword_cache_db import init_winner_cache_db
        init_winner_cache_db()
        logger.info("✅ Winner keyword cache initialized")
    except Exception as e:
        logger.warning(f"⚠️ Winner keyword cache init failed: {e}")

    # SERP 측정 사전계산 — worker 전용.
    # 예전에는 이 작업을 사용자 요청 경로에서 돌려 API 전체가 몇 분씩 멈췄다.
    if RUN_SCHEDULERS:
        try:
            from services.winner_keyword_precompute import winner_precompute_scheduler
            winner_precompute_scheduler.start(interval_seconds=3 * 3600)
            logger.info("✅ Winner keyword precompute started (every 3h, 2 categories)")
        except Exception as e:
            logger.warning(f"⚠️ Winner keyword precompute failed to start: {e}")

    # 블로그 지수 시계열 DB 초기화 (모든 프로세스 — 분석 응답이 여기 적재한다)
    try:
        from database.blog_index_history_db import init_index_history_db
        init_index_history_db()
        logger.info("✅ Blog index history table initialized")
    except Exception as e:
        logger.warning(f"⚠️ Blog index history init failed: {e}")

    # 지수 자동 스냅샷 — 분석을 안 한 날도 추이가 이어지도록 하루 1회 재측정.
    # worker 전용: API 프로세스에서 스크래핑을 돌리면 이벤트루프가 막힌다.
    if RUN_SCHEDULERS:
        try:
            from services.index_snapshot_scheduler import index_snapshot_scheduler
            index_snapshot_scheduler.start(interval_seconds=6 * 3600)
            logger.info("✅ Index snapshot scheduler started (every 6h, daily 1 point/blog)")
        except Exception as e:
            logger.warning(f"⚠️ Index snapshot scheduler failed to start: {e}")

    # 소잠 광고 시간대 게이트 — 수요가 얕은 새벽(기본 02-06시)에 광고를 닫는다.
    # 네이버 균등배분은 시간 가중이 없어 새벽에 수요의 2배가 나간다. API 로는
    # 광고그룹 시간대 타겟을 만들 수 없어(쓰기 미지원) 캠페인 userLock 으로 대신한다.
    # SOJAM_HOUR_GATE=1 일 때만 동작 — 배포만으로는 아무것도 바뀌지 않는다.
    if RUN_SCHEDULERS:
        try:
            from services.sojam_hour_gate import sojam_hour_gate_scheduler
            sojam_hour_gate_scheduler.start(interval_seconds=600)
        except Exception as e:
            logger.warning(f"⚠️ Sojam hour gate failed to start: {e}")

    # 새 글 누락 감시 — DB 는 모든 프로세스(API 가 읽는다), 워커는 worker 전용.
    # POST_WATCH=1 일 때만 돈다 — 배포만으로는 아무것도 바뀌지 않는다.
    try:
        from database.post_watch_db import init_post_watch_db, reap_stale_audits
        init_post_watch_db()
        # 전수 감사는 API 프로세스의 asyncio 태스크로 돈다. 재시작하면 그 태스크가
        # 사라지고 행만 'running' 으로 남아 진행률 막대가 영원히 돌고, 동시 실행
        # 제한에도 걸려 기능이 막힌다. 기동 때 한 번 닫아 준다.
        reap_stale_audits()
    except Exception as e:
        logger.warning(f"⚠️ Post watch DB init failed: {e}")
    if RUN_SCHEDULERS:
        try:
            from services.post_watch_scheduler import post_watch_scheduler
            post_watch_scheduler.start()
        except Exception as e:
            logger.warning(f"⚠️ Post watch scheduler failed to start: {e}")

    # 정기결제 갱신 — 저장된 빌링키로 만료된 구독을 다시 청구한다.
    # SUBSCRIPTION_RENEWAL=1 일 때만 돈다. 배포만으로 남의 카드를 긁지 않는다.
    if RUN_SCHEDULERS:
        try:
            from services.subscription_renewal import renewal_scheduler
            renewal_scheduler.start()
        except Exception as e:
            logger.warning(f"⚠️ Subscription renewal scheduler failed to start: {e}")

    # 비밀번호 재설정 토큰 테이블 — 없으면 재설정 요청이 첫 사용자에게서 터진다.
    try:
        from database.password_reset_db import init_password_reset_table
        init_password_reset_table()
    except Exception as e:
        logger.warning(f"⚠️ Password reset table init failed: {e}")

    # Notification DB 초기화
    try:
        from database.notification_db import get_notification_db
        get_notification_db()
        logger.info("✅ Notification tables initialized")
    except Exception as e:
        logger.warning(f"⚠️ Notification tables initialization failed: {e}")

    # Redis 연결 초기화 (선택적)
    if settings.REDIS_URL:
        try:
            # Redis 연결 코드 (필요 시 구현)
            logger.info("⚠️ Redis not configured (optional)")
        except Exception as e:
            logger.warning(f"⚠️ Redis connection failed (optional): {e}")

    # Sentry 초기화 (선택적)
    if settings.SENTRY_DSN:
        try:
            import sentry_sdk
            sentry_sdk.init(dsn=settings.SENTRY_DSN, environment=settings.APP_ENV)
            logger.info("✅ Sentry initialized")
        except Exception as e:
            logger.warning(f"⚠️ Sentry initialization failed (optional): {e}")

    # 천장 백테스트 이어받기 — 수시간~수십시간 run 이 재배포/재시작을 만나도 완주하게.
    # RUN_SCHEDULERS(=worker 프로세스)에서만: API 프로세스에서 돌리면 스크래핑이 이벤트루프 점유.
    if RUN_SCHEDULERS:
        try:
            from services.ceiling_backtest import resume_if_interrupted, backtest_watchdog_loop
            resumed = resume_if_interrupted(ignore_stale=True)  # 부팅 = 러너 없음이 확실
            if resumed:
                logger.warning(f"🔁 Ceiling backtest resumed: {resumed}")
            # 워치독: 재시작 없이 요청이 유실된 경우(오프로드 ack 타임아웃)도 5분 내 복구.
            asyncio.create_task(backtest_watchdog_loop())
            logger.info("✅ Ceiling backtest watchdog started (every 5 min)")
        except Exception as e:
            logger.warning(f"⚠️ Ceiling backtest resume failed: {e}")

        # SEO 측정 자체 루프 — GitHub 크론이 매시로 설정돼 있는데 실제로는
        # 3~6시간 간격으로만 뜬다(2026-09-27 실측). 그래서 큐에 26만 개를 쌓고도
        # 발행이 하루 17~85개였다. 기본은 꺼져 있고 SEO_MEASURE_LOOP=1 로 켠다.
        try:
            from services.seo_page_builder import MEASURE_LOOP_ENABLED, seo_measure_loop

            # SEO_LOOP_DEDICATED=1 이면 전용 프로세스(seo_measure_worker.py)가 맡는다.
            # 여기서 또 띄우면 같은 큐를 둘이 claim 한다 — KWV_DEDICATED 와 같은 규약.
            if MEASURE_LOOP_ENABLED and os.getenv("SEO_LOOP_DEDICATED") != "1":
                asyncio.create_task(seo_measure_loop())
                logger.info("✅ SEO 자체 측정 루프 started")
        except Exception as e:
            logger.warning(f"⚠️ SEO 측정 루프 기동 실패: {e}")

        # seed-explode 큐 워치독 — app 이 남긴 실행요청을 worker 가 집어 실행한다.
        # HTTP 오프로드는 8s ReadTimeout 으로 신뢰 불가라 이게 유일한 실행 트리거다.
        try:
            from services.seed_explode_queue import seed_explode_watchdog_loop
            asyncio.create_task(seed_explode_watchdog_loop())
            logger.info("✅ Seed-explode queue watchdog started (every 20s)")
        except Exception as e:
            logger.warning(f"⚠️ Seed-explode watchdog failed to start: {e}")

        # 키워드 판정 STAGE2 워치독 — 사용자 대기형이라 2초 틱(seed-explode 20초와 다름).
        # 기본은 **전용 프로세스**(verdict_worker.py, nice 5)가 돌린다. 여기서 또 돌리면
        # 두 프로세스가 같은 job 을 다투므로(claim 은 단일 워커 전제) 켜지 않는다.
        # KWV_DEDICATED 가 없으면(로컬·구버전 배포) 예전처럼 이 프로세스가 맡는다.
        if os.environ.get("KWV_DEDICATED") == "1":
            logger.info("↪️ Keyword-verdict watchdog: 전용 프로세스가 담당 (여기선 skip)")
        else:
            try:
                from services.keyword_verdict_queue import watchdog_loop as kwv_watchdog
                asyncio.create_task(kwv_watchdog())
                logger.info("✅ Keyword-verdict queue watchdog started (every 2s)")
            except Exception as e:
                logger.warning(f"⚠️ Keyword-verdict watchdog failed to start: {e}")

    yield

    # Shutdown - 빠른 종료 (타임아웃 방지)
    logger.info(f"🛑 {settings.APP_NAME} shutting down (fast mode)...")

    # 모든 스케줄러 빠르게 중지 (wait=False로 즉시 종료)
    schedulers_to_stop = [
        ("auto_learning_scheduler", "services.auto_learning_service"),
        ("backup_scheduler", "services.backup_service"),
        ("index_snapshot_scheduler", "services.index_snapshot_scheduler"),
        ("winner_precompute_scheduler", "services.winner_keyword_precompute"),
    ]

    for scheduler_name, module_name in schedulers_to_stop:
        try:
            module = __import__(module_name, fromlist=[scheduler_name])
            scheduler = getattr(module, scheduler_name, None)
            if scheduler and hasattr(scheduler, 'stop'):
                scheduler.stop()
        except Exception as e:
            logger.warning(f"⚠️ {scheduler_name} stop issue: {e}")

    logger.info("✅ All schedulers stopped")


# FastAPI 앱 생성
app = FastAPI(
    title=settings.APP_NAME,
    description="네이버 블로그 지수 측정 및 분석 API",
    version=settings.API_VERSION,
    debug=settings.DEBUG,
    lifespan=lifespan
)

# CORS 설정 - 프로덕션 도메인만 허용
ALLOWED_ORIGINS = [
    "https://blog-index-analyzer.vercel.app",
    "https://blog-index-analyzer-lv33.vercel.app",
    "https://blog-index-analyzer-lv33-fewfs-projects-83cc0821.vercel.app",
    "https://www.blrank.co.kr",
    "https://blrank.co.kr",
]

# Vercel 프리뷰 배포 (PR마다 생성) 자동 허용 regex
import re
ALLOWED_ORIGIN_REGEX = re.compile(r"^https://blog-index-analyzer(-[\w-]+)?-fewfs-projects-83cc0821\.vercel\.app$")

# 개발 환경에서는 localhost 추가
if settings.DEBUG or settings.APP_ENV == "development":
    ALLOWED_ORIGINS.extend([
        "http://localhost:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3000",
    ])

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=ALLOWED_ORIGIN_REGEX.pattern,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["*"],
    expose_headers=["*"],
    max_age=3600,  # preflight 캐시 1시간
)


# Rate Limiting Middleware
class RateLimitMiddleware(BaseHTTPMiddleware):
    """IP 기반 rate limiting (in-memory, 분/시간 단위)"""

    def __init__(self, app, requests_per_minute: int = 60, requests_per_hour: int = 1000):
        super().__init__(app)
        self.rpm = requests_per_minute
        self.rph = requests_per_hour
        self._minute_hits: dict[str, list[float]] = defaultdict(list)
        self._hour_hits: dict[str, list[float]] = defaultdict(list)
        self._last_cleanup = time.time()

    def _cleanup(self, now: float):
        """5분마다 오래된 기록 정리"""
        if now - self._last_cleanup < 300:
            return
        self._last_cleanup = now
        cutoff_minute = now - 60
        cutoff_hour = now - 3600
        for ip in list(self._minute_hits.keys()):
            self._minute_hits[ip] = [t for t in self._minute_hits[ip] if t > cutoff_minute]
            if not self._minute_hits[ip]:
                del self._minute_hits[ip]
        for ip in list(self._hour_hits.keys()):
            self._hour_hits[ip] = [t for t in self._hour_hits[ip] if t > cutoff_hour]
            if not self._hour_hits[ip]:
                del self._hour_hits[ip]

    @staticmethod
    def _client_ip(request: Request) -> str:
        """
        진짜 클라이언트 IP.

        ⚠️ request.client.host 를 그대로 쓰면 안 된다. Fly 프록시 뒤라 **모든 요청이
        같은 내부 IP(172.16.x.x)** 로 보이고, 그러면 rate limit 버킷이 하나로 합쳐져
        사이트 전체가 분당 한도를 공유한다. 실제로 그 상태에서 사용자가
        "서버에 연결할 수 없습니다" 를 봤다 — 429 자체가 아니라, 429 를 받은
        preflight(OPTIONS)가 실패해 브라우저가 응답을 통째로 막은 것이다.
        크롤러(구글·네이버)·크론·Vercel ISR 재검증까지 같은 버킷에 들어온다.
        """
        fly_ip = request.headers.get("fly-client-ip")
        if fly_ip:
            return fly_ip.strip()
        xff = request.headers.get("x-forwarded-for")
        if xff:
            # 첫 번째가 원 클라이언트
            return xff.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    async def dispatch(self, request: Request, call_next):
        # 헬스 체크는 rate limit 면제
        if request.url.path in ("/", "/health", "/deployment-test-v6"):
            return await call_next(request)

        # ⚠️ CORS preflight 는 절대 429 를 주면 안 된다. preflight 가 막히면
        # 브라우저는 본 요청을 보내지도 않고 '네트워크 오류' 로 처리해서,
        # 사용자에게 "서버에 연결할 수 없습니다" 라는 엉뚱한 메시지가 뜬다.
        # 본문도 없는 요청이라 부하도 사실상 없다.
        if request.method == "OPTIONS":
            return await call_next(request)

        # 방문 통계 비컨은 페이지마다 1회 날아온다. 여기서 429 를 주면
        # 통계가 비는데, 본문이 몇 바이트라 부하는 사실상 없다.
        if request.url.path == "/api/analytics/collect":
            return await call_next(request)

        # 내부 worker 프록시(127.0.0.1) 면제 — WorkerOffloadMiddleware 가 API→worker 로
        # 위임한 요청. 모두 동일 IP(localhost)라 하나의 버킷에 묶여 오탐 차단되고,
        # public 노출 없는 내부 트래픽이라 면제해도 안전.
        if request.client and request.client.host in ("127.0.0.1", "::1"):
            return await call_next(request)

        client_ip = self._client_ip(request)
        now = time.time()

        self._cleanup(now)

        # 분당 제한 체크
        cutoff_minute = now - 60
        self._minute_hits[client_ip] = [t for t in self._minute_hits[client_ip] if t > cutoff_minute]
        if len(self._minute_hits[client_ip]) >= self.rpm:
            return JSONResponse(
                status_code=429,
                content={"detail": "요청이 너무 많습니다. 잠시 후 다시 시도해주세요."},
                headers={"Retry-After": "60", **get_cors_headers(request)}
            )

        # 시간당 제한 체크
        cutoff_hour = now - 3600
        self._hour_hits[client_ip] = [t for t in self._hour_hits[client_ip] if t > cutoff_hour]
        if len(self._hour_hits[client_ip]) >= self.rph:
            return JSONResponse(
                status_code=429,
                content={"detail": "시간당 요청 한도를 초과했습니다. 잠시 후 다시 시도해주세요."},
                headers={"Retry-After": "300", **get_cors_headers(request)}
            )

        # 기록 추가
        self._minute_hits[client_ip].append(now)
        self._hour_hits[client_ip].append(now)

        response = await call_next(request)
        return response


app.add_middleware(
    RateLimitMiddleware,
    requests_per_minute=settings.RATE_LIMIT_PER_MINUTE,
    requests_per_hour=settings.RATE_LIMIT_PER_HOUR,
)


# ─────────────────────────────────────────────────────────────────────────────
# 느린 요청 기록
#
# 2026-09-23 에 /health 가 54초 걸리는 걸 한 번 잡았지만(프론트 '연결 끊김' 배지도 같은
# 사건이다), uvicorn 액세스 로그는 **소요 시간을 남기지 않아** 어느 경로가 범인인지
# 사후에 알 방법이 없었다. 멈춤은 간헐적이라 붙잡고 기다려서는 못 본다.
#
# 임계 초과 요청만 한 줄씩 남긴다. 정상 트래픽은 로그를 늘리지 않는다.
SLOW_REQUEST_MS = int(os.getenv("SLOW_REQUEST_MS", "2000"))


class SlowRequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        if elapsed_ms >= SLOW_REQUEST_MS:
            logger.warning(
                f"[slow] {elapsed_ms:.0f}ms {request.method} {request.url.path}"
                f"{('?' + request.url.query) if request.url.query else ''} "
                f"status={response.status_code} role={PROCESS_GROUP}"
            )
        return response


# ─────────────────────────────────────────────────────────────────────────────
# 요청 데드라인
#
# 2026-10-01 실측: `GET /api/blue-ocean/recommend` 한 건이 `[slow] 1202000ms` —
# 클라이언트가 300초에 끊고 간 뒤에도 서버는 **20분을 더 돌았다**. 그 20분 동안
# shared-cpu-2x 한 대의 이벤트루프가 막혀 /health 가 29~76초가 됐고, 프론트의
# SEO 라우트(백엔드 예산 6초)가 줄줄이 500 을 냈다. 동시 연결 4개로 재현된다.
#
# 핵심은 '느린 요청을 기록한다'가 아니라 **포기한 일을 실제로 멈춘다**는 것이다.
# BaseHTTPMiddleware 에서 asyncio.wait_for 로 감싸면 타임아웃 시 하위 태스크에
# CancelledError 가 전파되어 체인 전체가 정리된다 — 로깅만으로는 아무것도 안 멈춘다.
#
# 경로별 상한을 둔다: 측정/스크래핑 라우트는 본래 오래 걸리므로 넉넉히,
# 나머지는 짧게. 0 이면 끄는 것(비상 탈출구).
REQUEST_TIMEOUT_S = float(os.getenv("REQUEST_TIMEOUT_S", "60"))
# 네이버를 긁어야 끝나는 라우트 — 정상적으로도 수십 초가 걸린다.
SLOW_PATH_TIMEOUT_S = float(os.getenv("SLOW_PATH_TIMEOUT_S", "180"))
SLOW_PATH_PREFIXES = (
    "/api/blogs/analyze",
    # 2026-10-06 실측: 홈의 '키워드 검색'이 바로 이 경로다. 콜드 호출이 45~61초라
    # 일반 데드라인(60s)에 걸려 사용자가 60초를 기다린 끝에 504 를 받았다.
    # 데드라인의 목적은 폭주를 멈추는 것이고, 정상적으로 느린 측정을 끊는 게 아니다.
    "/api/blogs/search-keyword",
    "/api/blogs/related-keywords",
    "/api/blogs/analyze-post",
    "/api/blogs/draft-check",
    "/api/blogs/judge-keyword",
    "/api/blogs/verify-index",
    "/api/blogs/search-health",
    "/api/blogs/serp-difficulty",
    "/api/blogs/debug/",
    "/api/blue-ocean/",
    "/api/winner-keywords/",
    "/api/top-posts/analyze",
    "/api/keyword-analysis/",
    "/api/keyword-verdict/",
    "/api/comprehensive/",
    "/api/competitive-analysis/",
    "/api/content-lifespan/",
    "/api/seo/",
    "/api/naver-ad/",
    "/api/rank-tracker/",
    "/api/batch-learning/",
    "/api/learning/",
    "/api/ad-snapshot/",
    "/api/post-watch/",
)
# 데드라인을 걸면 안 되는 것 — 운영자/크론이 돌리는 장시간 작업.
# 이걸 안 빼두면 데드라인이 기존 운영 도구를 끊는다. 예: 천장 백테스트는
# fly.toml 의 BACKTEST_SCRAPE_TIMEOUT=420 이 전제다(키워드당 2분 이상).
# 사용자 트래픽이 아니라 운영자가 의도적으로 돌리는 것이므로 상한을 두지 않는다.
LONG_JOB_PREFIXES = (
    "/api/blogs/debug/",                  # 천장 백테스트·순위 정확도 측정
    "/api/naver-ad/keyword-pool/admin/",  # 풀 재구축 등 대량 작업
    "/api/naver-ad/keyword-pool/cron/",
    "/api/naver-ad/keywords/scale-register",
    "/api/naver-ad/keywords/volume-filter",
    "/api/seo/precompute",
    "/api/seo/enrich-volumes",
    "/api/seo/recompute-difficulty",
    "/api/batch-learning/",
    "/api/backup/",
    "/api/supabase/",
    "/api/rank-tracker/admin/",
    "/api/post-watch/admin/",
    # 매일 GitHub cron 이 부르는 예측 채점. 예측마다 블로그탭을 브라우저로 조회해 50건이면
    # 수 분이 걸린다 — 60초 상한에 걸려 2026-10-10 부터 매일 504 로 한 건도 채점되지 않았다.
    "/api/blogs/predictions/verify-pending",
)
DEADLINE_EXEMPT_PREFIXES = LONG_JOB_PREFIXES + tuple(
    x.strip() for x in (os.getenv("DEADLINE_EXEMPT_PREFIXES") or "").split(",") if x.strip()
)


# /api/blogs/{blog_id}/... 형태라 접두어로는 못 잡는다. 전부 analyze_blog 또는
# 네이버 스크래핑을 거치는 측정 경로다 — 접미어로 잡는다.
SLOW_PATH_SUFFIXES = (
    "/index",
    "/index-history",
    "/score-breakdown",
    "/diagnosis",
    "/exposure-ceiling",
    "/post-exposure",
    "/posting-history",
)


def _deadline_for(path: str) -> float:
    # 면제가 먼저다 — SLOW_PATH_PREFIXES 와 겹치는 경로가 있다
    # (예: /api/blogs/debug/ 는 /api/blogs/ 하위이고, /api/seo/precompute 도 /api/seo/ 하위다).
    if any(path.startswith(p) for p in DEADLINE_EXEMPT_PREFIXES):
        return 0.0
    if any(path.startswith(p) for p in SLOW_PATH_PREFIXES):
        return SLOW_PATH_TIMEOUT_S
    if path.startswith("/api/blogs/") and path.endswith(SLOW_PATH_SUFFIXES):
        return SLOW_PATH_TIMEOUT_S
    return REQUEST_TIMEOUT_S


class RequestDeadlineMiddleware:
    """순수 ASGI 미들웨어.

    ⚠️ BaseHTTPMiddleware 로 구현하면 안 된다. starlette 0.27(= fastapi 0.104.1 이
    고정하는 버전)에서 `asyncio.wait_for(call_next(request))` 는 **교착한다** —
    call_next 가 anyio task group 위에 서 있어서, 밖에서 취소하면 그룹의 __aexit__ 가
    자식 태스크를 기다리며 멈춘다. 로컬 실측에서 정상 요청조차 응답이 돌아오지 않았다.
    ASGI 레벨에서 감싸면 task group 이 끼지 않아 취소가 그대로 전파된다.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)

        limit = _deadline_for(scope.get("path", ""))
        if limit <= 0:
            return await self.app(scope, receive, send)

        started = False

        async def send_wrapper(message):
            nonlocal started
            if message.get("type") == "http.response.start":
                started = True
            await send(message)

        try:
            await asyncio.wait_for(self.app(scope, receive, send_wrapper), timeout=limit)
        except asyncio.TimeoutError:
            path = scope.get("path", "")
            qs = (scope.get("query_string") or b"").decode("latin-1")
            logger.error(
                f"[deadline] {limit:.0f}s 초과로 취소 {scope.get('method')} {path}"
                f"{('?' + qs) if qs else ''} role={PROCESS_GROUP}"
            )
            if started:
                # 헤더가 이미 나갔으면 상태코드를 바꿀 수 없다. 여기서 끝낸다.
                return
            response = JSONResponse(
                status_code=504,
                content={
                    "detail": (
                        "처리 시간이 한도를 넘어 중단했습니다. "
                        "범위를 좁혀 다시 시도해 주세요."
                    ),
                    "error_code": "REQUEST_DEADLINE_EXCEEDED",
                    "limit_seconds": limit,
                },
            )
            await response(scope, receive, send)


# Security Headers Middleware
class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """보안 응답 헤더 추가"""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if not settings.DEBUG:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response


app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(SlowRequestLogMiddleware)


# ─────────────────────────────────────────────────────────────────────────────
# Worker Offload Middleware — HTTP-트리거 무거운 키워드풀 마이닝을 worker(:8001)로 위임.
#
# 배경(근본 원인): entrypoint.sh 가 cron 스케줄러를 worker 프로세스로 분리했으나,
# 사용자/필러 스크립트가 직접 POST 하는 마이닝 엔드포인트(seed-explode-register,
# trigger-now 등)는 FastAPI BackgroundTask 로 **API 프로세스 이벤트 루프**에서 실행됐다.
# 필러가 30초마다 발사 → _run_seed_explode 코루틴(naver keywordstool ×수십 시드 +
# 429/ConnectTimeout 재시도)이 API 루프를 영구 점유 → login 등 모든 async 요청이
# 수십~98초 hang (sync def·/health 도 공유 2 CPU 포화로 동반 지연). 2-프로세스 분리가
# cron 만 옮기고 HTTP-트리거 경로는 못 옮겨 우회됐던 구조 결함.
#
# 해결: ROLE==app 프로세스는 아래 HEAVY 경로의 POST 를 내부 worker(:8001)로 그대로
# 프록시하고 worker 의 응답을 즉시 반환. worker(ROLE=worker)는 이 미들웨어가 비활성이라
# 자기 루프에서 BackgroundTask 실행 → API 루프는 절대 마이닝에 안 막힘. 별도 프로세스라
# asyncio 루프/세마포어(NAVER_API_GLOBAL_SEMAPHORE) affinity 문제도 없음. 필러 fill 은
# 그대로 작동(요청은 200 ack 즉시 수신, 무거운 작업은 worker 가 수행).
#
# 읽기(GET stats/accounts)·가벼운 저장(seeds/domain-profile)은 목록에서 제외 — API 가
# 즉시 처리해야 페이지가 빠름. 새 무거운 트리거 엔드포인트 추가 시 아래 set 에 등록.
# ROLE 미설정(=all, 로컬/단일프로세스)·worker 에서는 전부 비활성 → 로컬 실행.
# ─────────────────────────────────────────────────────────────────────────────
import httpx as _httpx_offload
from starlette.responses import Response as _StarletteResponse

# 루프로 반복 호출돼 API 루프를 포화시키는 **fire-and-forget**(응답은 정적 ack, 동기 결과
# 불필요) 마이닝 트리거만 대상. 일회성 클릭 + 동기 결과 표시 엔드포인트(rebuild/reconcile/
# cleanup-by-score 등)는 제외 — 포화 원인이 아니고, 프록시하면 결과 데이터 UX 깨짐.
_WORKER_OFFLOAD_PATHS = frozenset({
    "/api/naver-ad/keyword-pool/trigger-now",             # 페이지 '즉시발굴'(fire-and-forget)
    "/api/naver-ad/keyword-pool/admin/run",               # 관리자 즉시발굴(동일 패턴)
    # NOTE: keyword-pool/seed-explode-register 도 **오프로드에서 제외**(2026-07-30) — 아래
    # ceiling-backtest 와 완전히 같은 증상을 냈다. 실측: 4회 연속 요청 + 등록 드라이버
    # 90회 재시도(30분)가 **전부 정확히 8.1~8.2초**에 `{"queued":true}` 만 받고 끝났고
    # pool 불변·seed_explode run 0건. 워커는 살아있었다(register 크론 45~90초마다 정상).
    # 핸들러는 add_task 후 즉시 return 이라 정상이면 0.3s 다 → 원인은 워커 uvicorn 루프의
    # 장시간 블로킹(자동완성 마이닝 틱이 계정당 3~4분 점유). restart 로도 안 고쳐진다.
    # → app 은 services/seed_explode_queue 에 큐 파일만 쓰고 worker 워치독이 집어 실행한다.
    # NOTE: blogs/debug/ceiling-backtest 는 **오프로드 안 함** — 프록시가 8s ReadTimeout 후
    # httpx 를 닫으면 worker 요청이 끊겨 핸들러가 아예 안 돌았다(2026-07-27 실측, 202 만 받고
    # 무실행). 대신 app 핸들러는 /data 에 요청파일만 쓰고(가벼움) worker 워치독이 claim 해
    # 실행한다 — 제어는 HTTP, 실행 트리거는 공유 볼륨.
    # NOTE: extension/image-backfill 도 offload 에서 제외 — 워커(nice 19)가 cron 으로 포화되면
    # 이미지 백필(그룹당 조회+생성 2콜)이 CPU 굶음 + cron 과 네이버 API 경쟁으로 breaker 반복
    # OPEN → 후반 그룹 이미지 대량 누락. backfill-creative 와 동일하게 app 프로세스(scheduler
    # OFF·free loop)에서 직접 돌려야 0.12s 페이싱으로 안정 완주(텍스트 백필 실측 0실패).
    # NOTE: ads/backfill-creative 는 offload 에서 제외 — 워커(nice 19)가 cron 으로 포화돼
    # 8s 안에 ack 못하면 API 가 연결을 끊고 Starlette 가 background task(_run)를 건너뛰어
    # **일회성** 백필이 영영 시작 못 함(202 만 받고 무실행). 응답을 끝까지 기다리는
    # 클라이언트로 app 프로세스(scheduler OFF·free loop)에서 직접 돌리면 안정 완주.
    # I/O 바운드(네이버 await)라 0.12s 페이싱이면 login 등 다른 요청도 안 막힘.
    # NOTE: /api/seo/precompute 도 offload 에서 제외 — 위 seed-explode-register 와 같은
    # 패턴(add_task 후 즉시 return)이라 프록시하면 8s ack 만 받고 무실행이 될 수 있다.
    # 대신 배치 크기를 제한하고(limit, 기본 10) 키워드 사이에 2초씩 양보해
    # 이벤트루프를 굶기지 않는다. 상시 대량 생성으로 키우려면 이 방식이 아니라
    # keyword_verdict_queue 처럼 큐 파일 + worker 워치독으로 옮겨야 한다.
})
_WORKER_INTERNAL_URL = os.getenv("WORKER_INTERNAL_URL", "http://127.0.0.1:8001")
_OFFLOAD_ROLE = os.getenv("ROLE", "all")


class WorkerOffloadMiddleware(BaseHTTPMiddleware):
    """ROLE==app: 무거운 마이닝 POST 를 worker 로 프록시해 API 이벤트 루프를 보호."""

    async def dispatch(self, request: Request, call_next):
        if (
            _OFFLOAD_ROLE == "app"
            and request.method == "POST"
            and request.url.path in _WORKER_OFFLOAD_PATHS
        ):
            body = await request.body()
            fwd_headers = {
                k: v for k, v in request.headers.items()
                if k.lower() not in ("host", "content-length", "connection")
            }
            fwd_headers["x-offloaded-from-api"] = "1"
            url = _WORKER_INTERNAL_URL + request.url.path
            if request.url.query:
                url += "?" + request.url.query
            try:
                # read timeout 짧게(8s) — worker 가 즉시 ack 하면 그 응답을 반환. 못하면
                # (worker 루프가 자기 cron 으로 포화) ReadTimeout → 요청은 이미 worker
                # 소켓에 전달됐으니 worker 가 루프 풀리는 대로 처리. **절대 로컬 실행 안 함**
                # (로컬 폴백이 바로 login 을 막던 원흉) → 즉시 합성 ack 반환.
                async with _httpx_offload.AsyncClient(
                    timeout=_httpx_offload.Timeout(connect=2.0, read=8.0, write=8.0, pool=2.0)
                ) as hc:
                    wr = await hc.request("POST", url, content=body, headers=fwd_headers)
                resp_headers = {}
                ct = wr.headers.get("content-type")
                if ct:
                    resp_headers["content-type"] = ct
                return _StarletteResponse(
                    content=wr.content, status_code=wr.status_code, headers=resp_headers,
                )
            except (_httpx_offload.ReadTimeout, _httpx_offload.PoolTimeout, _httpx_offload.WriteTimeout):
                # worker 가 8s 안에 ack 못함(루프 포화) — 요청은 전달됨. 비동기 ack 즉시 반환,
                # 무거운 작업은 worker 가 처리. fire-and-forget 엔드포인트라 동기 결과 불필요.
                logger.info(f"[worker-offload] {request.url.path} → worker async(202)")
                return JSONResponse(status_code=202, content={
                    "success": True, "queued": True, "async": True,
                    "message": "백그라운드 워커에 전달됨(비동기 처리). 진행은 stats/실행 이력에서 확인.",
                })
            except Exception as e:
                # 연결 자체 실패(worker 다운/부팅중 등) — API 루프 보호가 최우선이므로
                # 로컬 실행 절대 안 함. 503 으로 호출측이 재시도. worker 는 entrypoint trap
                # 으로 API 와 생사 동행하므로 평상시 도달 가능.
                logger.warning(
                    f"[worker-offload] 프록시 연결실패 path={request.url.path} "
                    f"{type(e).__name__}: {str(e)[:120]} — 503(로컬 실행 안 함)"
                )
                return JSONResponse(status_code=503, content={
                    "success": False, "error": "worker_unavailable",
                    "message": "백그라운드 워커 일시 불가 — 잠시 후 재시도하세요.",
                })
        return await call_next(request)


app.add_middleware(WorkerOffloadMiddleware)

# ⚠️ 가장 마지막에 add = 가장 바깥 레이어.
# 데드라인은 모든 미들웨어(워커 위임·레이트리밋 포함)를 감싸야 의미가 있다.
# 이 줄 아래에 add_middleware 를 추가하면 그 미들웨어는 데드라인 밖으로 나간다.
app.add_middleware(RequestDeadlineMiddleware)


# CORS 헤더 헬퍼 함수 (에러 응답용 - 미들웨어가 처리하지 못하는 경우)
def get_cors_headers(request: Request = None):
    origin = "*"
    if request:
        req_origin = request.headers.get("origin", "")
        if req_origin in ALLOWED_ORIGINS:
            origin = req_origin
        elif ALLOWED_ORIGINS:
            origin = ALLOWED_ORIGINS[0]
    elif ALLOWED_ORIGINS:
        origin = ALLOWED_ORIGINS[0]
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS, PATCH",
        "Access-Control-Allow-Headers": "*",
    }

# 422 Validation Error 상세 로깅
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    logger.error(f"Validation error on {request.method} {request.url}")
    logger.error(f"Validation errors: {exc.errors()}")
    logger.error(f"Request body: {exc.body if hasattr(exc, 'body') else 'N/A'}")
    return JSONResponse(
        status_code=422,
        content={"detail": exc.errors()},
        headers=get_cors_headers(request)
    )

# HTTP 예외 핸들러 (CORS 헤더 포함)
@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    logger.error(f"HTTP error {exc.status_code} on {request.method} {request.url}: {exc.detail}")
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=get_cors_headers(request)
    )

# Naver API circuit breaker OPEN — 503 으로 즉시 회신해서 클라이언트가 빠르게 fallback
from services.naver_ad_service import NaverApiCircuitOpenError

@app.exception_handler(NaverApiCircuitOpenError)
async def naver_api_circuit_open_handler(request: Request, exc: NaverApiCircuitOpenError):
    logger.warning(f"NaverApiCircuitOpenError on {request.method} {request.url}: {str(exc)}")
    return JSONResponse(
        status_code=503,
        content={"detail": str(exc), "circuit": "open"},
        headers=get_cors_headers(request)
    )

# 일반 예외 핸들러 (CORS 헤더 포함)
@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled error on {request.method} {request.url}: {str(exc)}")
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
        headers=get_cors_headers(request)
    )


@app.get("/api/whoami-ip")
async def whoami_ip(request: Request):
    """호출자에게 '서버가 보는 당신의 IP' 를 돌려준다.

    `user_id` 쿼리 폴백을 허용 IP 로 좁히면서 필요해졌다. 허용목록에 넣을 값을
    알아야 하는데, 프록시 뒤라 로컬에서는 자기 출구 IP 를 알 수 없다.
    자기 IP 만 알려주므로 남의 정보는 새지 않는다. 허용목록 내용도 보여주지 않고
    통과 여부만 답한다.
    """
    from routers.auth_deps import _client_ip, _ip_allowed
    ip = _client_ip(request)
    return {"ip": ip, "fallback_allowed": _ip_allowed(ip)}


# 배포 테스트 엔드포인트 v6 - 라우트 등록 확인용
@app.get("/deployment-test-v6")
async def deployment_test_v6():
    """배포 확인용 테스트 엔드포인트 v6"""
    return {"status": "v6-route-check", "timestamp": "2026-01-29T20:55"}


@app.get("/")
async def root():
    """헬스 체크"""
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "version": settings.API_VERSION,
        "environment": settings.APP_ENV
    }


@app.get("/health")
async def health_check():
    """헬스 체크 - 기본 상태만 반환 (상세 정보는 /api/admin/health에서)"""
    # 기본 상태 체크
    is_healthy = True
    try:
        from database.sqlite_db import get_sqlite_client
        client = get_sqlite_client()
        client.execute_query("SELECT 1")
    except Exception:
        is_healthy = False

    return {
        "status": "healthy" if is_healthy else "degraded",
        "service": settings.APP_NAME,
        "version": settings.API_VERSION
    }


# 라우터 등록
from routers import auth, blogs, comprehensive_analysis, system
from routers import learning, backup, supabase_sync, batch_learning, top_posts
from routers import subscription, payment, naver_ad, content_lifespan, admin, compliance
from routers import rank_tracker
from routers import user_blogs
from routers import keyword_analysis
from routers import keyword_verdict
from routers import seo_pages
from routers import ad_snapshot
from routers import site_analytics
from routers import revenue
from routers import blue_ocean
from routers import notification
from routers import winner_keywords
from routers import profitable_keywords
from routers import competitive_analysis
from routers import post_watch
from routers import ai_citation as ai_citation_router
from routers import citation_radar, keyword_recommend, near_page, visit_drop
from routers import growth
from routers import blog_card
from routers import fleet

app.include_router(auth.router, prefix="/api/auth", tags=["인증"])
app.include_router(admin.router, prefix="/api/admin", tags=["관리자"])
app.include_router(compliance.router, prefix="/api/compliance", tags=["법적준수"])
app.include_router(blogs.router, prefix="/api/blogs", tags=["블로그"])
app.include_router(comprehensive_analysis.router, prefix="/api/comprehensive", tags=["종합분석"])
app.include_router(system.router, prefix="/api/system", tags=["시스템"])
app.include_router(learning.router, prefix="/api/learning", tags=["학습엔진"])
app.include_router(backup.router, prefix="/api/backup", tags=["백업관리"])
app.include_router(supabase_sync.router, prefix="/api/supabase", tags=["Supabase동기화"])
app.include_router(batch_learning.router, prefix="/api/batch-learning", tags=["대량학습"])
app.include_router(top_posts.router, prefix="/api/top-posts", tags=["상위글분석"])
app.include_router(subscription.router, prefix="/api/subscription", tags=["구독관리"])
app.include_router(payment.router, prefix="/api/payment", tags=["결제"])
app.include_router(naver_ad.router, prefix="/api/naver-ad", tags=["네이버광고최적화"])
app.include_router(content_lifespan.router, prefix="/api/content-lifespan", tags=["콘텐츠수명분석"])
app.include_router(rank_tracker.router, prefix="/api/rank-tracker", tags=["순위추적"])
app.include_router(user_blogs.router, prefix="/api/user-blogs", tags=["사용자블로그"])
app.include_router(keyword_analysis.router, prefix="/api/keyword-analysis", tags=["키워드분석"])
app.include_router(revenue.router, prefix="/api/revenue", tags=["수익관리"])
app.include_router(blue_ocean.router, prefix="/api/blue-ocean", tags=["블루오션키워드"])
app.include_router(notification.router, tags=["알림시스템"])
app.include_router(winner_keywords.router, prefix="/api/winner-keywords", tags=["1위보장키워드"])
app.include_router(profitable_keywords.router, prefix="/api", tags=["수익성키워드"])
app.include_router(competitive_analysis.router, tags=["경쟁력분석"])
# 키워드 상위노출 판정 v2 (2단 응답) — prefix 는 라우터에 이미 있음
app.include_router(keyword_verdict.router)
# 프로그래매틱 SEO 키워드 페이지 (읽기는 캐시라 밀리초) — prefix 는 라우터에 이미 있음
app.include_router(seo_pages.router)
# 사이트 방문 통계 — 수집은 공개(브라우저 비컨), 조회는 관리자 전용
app.include_router(site_analytics.router)
# 광고 스냅샷 — 성과 시계열·엔티티 상태·변경 이력. 수집은 CRON_TOKEN 전용
app.include_router(ad_snapshot.router)
# 새 글 누락 감시 — 1단계는 관리자 전용 (판정 정확도 검증 후 사용자에게 연다)
app.include_router(post_watch.router)
app.include_router(ai_citation_router.router)
app.include_router(citation_radar.router)
app.include_router(keyword_recommend.router)
app.include_router(near_page.router)
app.include_router(visit_drop.router)
# 성장 진단 — 가입·결제 퍼널을 세계 SaaS 벤치마크와 대조한다. 관리자 전용
app.include_router(growth.router)
# 블로그 등급 증명 카드 — 저장된 결과만 읽는 공개 요약 (/api/blog-card/{blog_id})
app.include_router(blog_card.router, prefix="/api/blog-card", tags=["등급카드"])
# 업체용 — 여러 블로그 자기잠식 진단. prefix 는 라우터에 있음
app.include_router(fleet.router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG
    )
