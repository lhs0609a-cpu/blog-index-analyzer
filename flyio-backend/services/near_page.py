"""
"조금만 고치면 1페이지" — 11~20위 글을 찾고, 1페이지 글과 비교한다.

scan    — 최근 글 제목에서 키워드를 뽑아 실제 블로그탭 순위를 잰다.
compare — 키워드 하나의 순위를 지금 다시 재고, 1페이지 글과 내 글을 비교한다.

순위는 판정과 같은 실제 검색결과(keyword_verdict.serp_snapshot)만 쓴다. 검색 API 순위는
실제 순서와 달라 **무엇을 먼저 잴지 고르는 데만** 쓰고 화면에 내보내지 않는다.
프로덕션에서 검색결과는 브라우저로만 읽히므로 두 작업 모두 판정 워커에서 돈다.
"""
import asyncio
import hashlib
import logging
import re
from typing import Dict, List, Optional

import httpx

from database import near_page_db as db
from services import post_compare as pc

logger = logging.getLogger(__name__)

PAGE1 = 10
NEAR_MAX = 20
SCAN_POSTS = 30         # 후보를 뽑을 최근 글 수
TOP_POSTS = 8           # 비교할 1페이지 글 수
SERP_ROWS = 30
HINT_POOL = 60          # 검색 API 로 미리 훑을 후보 수
MIN_VOLUME = 30         # 연관 키워드는 이보다 많이 찾는 것만 후보로 넣는다
BIG_VOLUME = 30_000     # 순위 짐작이 없는데 이보다 크면 대개 30위 밖이다
MAX_FAILS = 3           # 검색결과를 연달아 못 읽으면 차단으로 보고 멈춘다
POLL_S = 2


class JobError(Exception):
    """사용자에게 그대로 보여 줄 실패 사유."""


def classify(rank: Optional[int], depth: int) -> str:
    if rank is None:
        # 20위까지도 못 읽었으면 '없다'고 말할 수 없다
        return "out" if depth >= NEAR_MAX else "unknown"
    return "page1" if rank <= PAGE1 else "near" if rank <= NEAR_MAX else "far"


async def _serp(keyword: str) -> Optional[Dict]:
    """순위로 믿을 수 있는 검색결과만. 아니면 None."""
    from services.keyword_verdict import SERP_FRESH_TTL, serp_snapshot
    s = await serp_snapshot(keyword, limit=SERP_ROWS, max_age=SERP_FRESH_TTL)
    return s if s.get("ok") and s.get("parse_mode") == "list" and s.get("rows") else None


async def _yield_to_verdicts() -> None:
    """같은 워커의 키워드 판정을 기다리는 사람이 있으면 최대 2분 비켜 준다."""
    from services.keyword_verdict_queue import has_pending
    for _ in range(24):
        if not has_pending():
            return
        await asyncio.sleep(5)


async def _posts(blog_id: str) -> List[Dict]:
    from routers.content_lifespan import fetch_blog_posts_via_rss
    return await fetch_blog_posts_via_rss(blog_id) or []


# ── 찾기 ──────────────────────────────────────────────────────────

def title_words(title: str) -> set:
    from services.keyword_extractor import KeywordExtractor
    ex, words = KeywordExtractor(), set()
    for w in re.findall(r"[가-힣]+|[a-z]+|[0-9][0-9.]*(?:[가-힣]+|[a-z]+)?", title.lower()):
        words |= {w, ex._remove_josa(w)}
    return {w for w in words if len(w) >= 2}


def spaced(keyword: str, words: set) -> Optional[str]:
    """붙여 쓴 키워드를 제목에 나온 단어로 나눈다. 제목의 말만으로 안 만들어지면 None.

    '실업급여신청방법' + '실업급여 신청 방법 2026' → '실업급여 신청 방법'
    """
    compact = pc.squash(keyword)
    best: Dict[int, List[str]] = {0: []}      # 끝 위치 → 가장 적은 조각
    for end in range(1, len(compact) + 1):
        for w in words:
            start = end - len(w)
            if start in best and compact[start:end] == w:
                if end not in best or len(best[start]) + 1 < len(best[end]):
                    best[end] = best[start] + [w]
    return " ".join(best[len(compact)]) if len(compact) in best and compact else None


def build_pool(posts: List[Dict], volumes: Dict[str, int]) -> List[Dict]:
    """글 제목으로 만들 수 있는 키워드들. 실제로 검색되는 연관 키워드를 함께 본다.

    제목에서 뽑은 구체적인 말만 재면 대부분 이미 1~2위라, 정작 고칠 만한 글이 안 나온다.
    """
    from services.keyword_extractor import KeywordExtractor
    ex, vol = KeywordExtractor(), {pc.squash(k): v for k, v in volumes.items()}
    related = [k for k, v in vol.items() if v >= MIN_VOLUME and len(k) >= 3]
    pool: Dict[str, Dict] = {}
    for p in posts:
        title = p.get("title") or ""
        flat, words = pc.squash(title), title_words(title)
        own = [pc.squash(k) for k in ex.extract(title) if len(k) >= 3]
        # 첫 두 글자가 제목에 없으면 나눠 볼 필요도 없다 (연관 키워드는 수천 개다)
        for kw in own + [k for k in related if k[:2] in flat]:
            if kw in pool:
                continue
            text = spaced(kw, words)
            if text is None and kw not in own:
                continue
            if kw not in own and " " not in text and len(kw) < 4:
                continue        # '토스' 같은 한 단어는 내 글의 키워드라고 볼 수 없다
            pool[kw] = {"keyword": text or kw, "volume": vol.get(kw),
                        "post_title": title, "post_url": p.get("link")}
    return list(pool.values())


def order_candidates(items: List[Dict], count: int) -> List[Dict]:
    """먼저 잴 순서. 1페이지 근처로 짐작되는 것 → 못 찾은 것 → 이미 상위로 짐작되는 것, 각각 검색량순."""
    known = any(c["volume"] for c in items)

    def key(c: Dict):
        # 다른 키워드는 검색량이 나왔는데 이것만 없으면 사람들이 찾지 않거나 잘못 잘린 말이다
        if known and c["volume"] is None:
            return 5, 0
        hint, volume = c.get("hint"), c["volume"] or 0
        if hint is None:
            group = 2 if volume <= BIG_VOLUME else 4
        else:
            group = 0 if hint > 7 else 1 if hint > 3 else 3
        return group, -volume
    # 검색량이 0으로 확인된 말은 이겨도 유입이 없다. 못 잰 것(None)은 맨 뒤로 보낸다.
    picked, rest, per_post = [], [], {}
    for c in sorted((c for c in items if c["volume"] != 0), key=key):
        # 글 하나의 비슷한 키워드가 자리를 다 차지하지 않게 글마다 두 개까지 먼저 뽑는다
        n = per_post[c["post_title"]] = per_post.get(c["post_title"], 0) + 1
        (picked if n <= 2 else rest).append(c)
    return (picked + rest)[:count]


async def keyword_pool(posts: List[Dict], blog_id: str) -> List[Dict]:
    """글 제목의 키워드와 검색량, 순위 짐작(hint). hint 는 순서를 정하는 데만 쓴다."""
    from services.citation_radar import keywords_from_posts
    from services.exposure_ceiling import _fetch_volumes
    from services.rank_checker import RankChecker

    # 제목 구분 기호로 전각 '｜'를 많이 쓰는데 키워드 추출기는 반각만 안다
    posts = [{**p, "title": (p.get("title") or "").replace("｜", "|")} for p in posts[:SCAN_POSTS]]
    try:
        volumes = await _fetch_volumes([i["keyword"] for i in keywords_from_posts(posts, SCAN_POSTS)])
    except Exception as e:
        logger.warning(f"[near] 검색량 조회 실패: {e}")
        volumes = {}
    pool = await asyncio.to_thread(build_pool, posts, volumes)
    items = sorted((i for i in pool if i["volume"] != 0),
                   key=lambda i: (not i["volume"], (i["volume"] or 0) > BIG_VOLUME, -(i["volume"] or 0)))[:HINT_POOL]
    checker, sem = RankChecker(), asyncio.Semaphore(5)

    async def hint(i: Dict) -> None:
        async with sem:
            _, i["hint"] = await checker.measure_blog_tab_rank(i["keyword"], blog_id, SERP_ROWS)
    try:
        await asyncio.gather(*(hint(i) for i in items))
    finally:
        await checker.close()
    return items


async def _candidates(posts: List[Dict], blog_id: str, count: int) -> List[Dict]:
    return order_candidates(await keyword_pool(posts, blog_id), count)


async def measure_item(c: Dict, blog_id: str) -> Dict:
    """키워드 하나의 실제 순위. 못 읽었으면 state='unknown'."""
    item = {k: c[k] for k in ("keyword", "volume", "post_title", "post_url")}
    serp = await _serp(c["keyword"])
    if not serp:
        return {**item, "rank": None, "state": "unknown"}
    rows = serp["rows"]
    row = next((r for r in rows if r["blog_id"] == blog_id), None)
    if row:     # 이 키워드로 실제 걸린 글은 키워드를 뽑은 글과 다를 수 있다
        item.update(post_title=row["post_title"], post_url=row["post_url"])
    return {**item, "rank": row and row["rank"], "state": classify(row and row["rank"], rows[-1]["rank"])}


async def run_scan(job: Dict) -> None:
    from services.keyword_verdict import resolve_my_blog_id

    blog_id, moved_from = await resolve_my_blog_id(job["blog_id"])
    posts = await _posts(blog_id)
    if not posts:
        raise JobError("최근 글을 읽지 못했습니다. 블로그 주소와 공개 설정을 확인해주세요")
    todo = await _candidates(posts, blog_id, job["size"])
    if not todo:
        raise JobError("최근 글 제목에서 검색 키워드를 찾지 못했습니다")

    result = {"total": len(todo), "items": [], "moved_from": moved_from}
    db.save_result(job["id"], result, blog_id)
    fails = 0
    for c in todo:
        await _yield_to_verdicts()
        item = await measure_item(c, blog_id)
        fails = fails + 1 if item["state"] == "unknown" else 0
        result["items"].append(item)
        db.save_result(job["id"], result, blog_id)
        if fails >= MAX_FAILS:
            break
    if all(i["state"] == "unknown" for i in result["items"]):
        raise JobError("네이버 검색 결과를 읽지 못했습니다. 잠시 후 다시 시도해주세요")
    result["total"] = len(result["items"])
    db.save_result(job["id"], result, blog_id, done=True)


# ── 비교 ──────────────────────────────────────────────────────────

def last_measure(user_id: int, blog_id: str, keyword: str, before: Optional[str] = None) -> Optional[Dict]:
    """이 키워드의 직전 순위. {rank, state, at, digest, post_url}"""
    for j in db.history(user_id, blog_id):
        r = j["result"] or {}
        if j["status"] != "done" or j["id"] == before:
            continue
        if j["kind"] == "compare" and j["keyword"] == keyword:
            return {"rank": r["rank"], "state": r["state"], "at": j["done_at"],
                    "digest": r.get("digest"), "post_url": r["mine"]["url"]}
        if j["kind"] in ("scan", "drop"):
            hit = next((i for i in r.get("items", []) if i["keyword"] == keyword and i["state"] != "unknown"), None)
            if hit:
                return {"rank": hit["rank"], "state": hit["state"], "at": j["done_at"],
                        "digest": None, "post_url": hit["post_url"]}
    return None


async def _my_post_url(blog_id: str, keyword: str, prev: Optional[Dict]) -> Optional[str]:
    """검색결과 밖일 때 비교할 내 글: 직전에 본 글 → 제목에 키워드가 든 최근 글."""
    from services.keyword_verdict import _title_mentions
    if prev and prev["post_url"]:
        return prev["post_url"]
    return next((p["link"] for p in await _posts(blog_id)
                 if p.get("link") and _title_mentions(p["title"], keyword)), None)


async def run_compare(job: Dict) -> None:
    from services.keyword_verdict import resolve_my_blog_id

    keyword = job["keyword"]
    blog_id, _ = await resolve_my_blog_id(job["blog_id"])
    await _yield_to_verdicts()
    serp = await _serp(keyword)
    if not serp:
        raise JobError("네이버 검색 결과를 읽지 못했습니다. 잠시 후 다시 시도해주세요")
    rows = serp["rows"]
    row = next((r for r in rows if r["blog_id"] == blog_id), None)
    prev = last_measure(job["user_id"], blog_id, keyword, before=job["id"])
    url = row["post_url"] if row else await _my_post_url(blog_id, keyword, prev)
    if not url:
        raise JobError(f"'{keyword}'로 쓴 글을 찾지 못했습니다. 30위 안에 없고, 최근 글 제목에도 이 키워드가 없습니다")

    targets = [r for r in rows if r["rank"] <= PAGE1 and r["blog_id"] != blog_id][:TOP_POSTS]
    async with httpx.AsyncClient(follow_redirects=True) as client:
        sem = asyncio.Semaphore(3)      # 한꺼번에 몰면 네이버가 막는다(routers/blogs 실측)

        async def read(u: str):
            async with sem:
                return await pc.fetch_post(client, u)
        mine, *tops = await asyncio.gather(read(url), *(read(r["post_url"]) for r in targets))
    if not mine:
        raise JobError("내 글을 읽지 못했습니다. 글이 전체공개인지 확인해주세요")
    pairs = [(r, t) for r, t in zip(targets, tops) if t]
    if len(pairs) < pc.MIN_TOPS:
        raise JobError("1페이지 글을 충분히 읽지 못해 비교할 수 없습니다. 잠시 후 다시 시도해주세요")

    result = await asyncio.to_thread(pc.compare, mine, [t for _, t in pairs], keyword)
    rank = row["rank"] if row else None
    digest = hashlib.sha1((mine["title"] + mine["text"] + str(mine["images"])).encode()).hexdigest()
    result.update(
        rank=rank, state=classify(rank, rows[-1]["rank"]), digest=digest,
        mine={"title": mine["title"], "url": mine["url"]},
        tops=[{"rank": r["rank"], "title": t["title"], "url": t["url"], "headings": t["headings"][:12]}
              for r, t in pairs],
        previous=prev and {
            "rank": prev["rank"], "state": prev["state"], "at": prev["at"],
            # 같은 글을 이전에 읽어 둔 적이 있을 때만 '고쳤다/그대로다'를 말할 수 있다
            "edited": prev["digest"] != digest if prev["digest"] and prev["post_url"] == mine["url"] else None},
    )
    db.save_result(job["id"], result, blog_id, done=True)


# ── 실행 ──────────────────────────────────────────────────────────

async def run_pending() -> None:
    from services.visit_drop import run_drop
    runners = {"scan": run_scan, "compare": run_compare, "drop": run_drop}
    while job := db.claim():
        try:
            await runners[job["kind"]](job)
        except JobError as e:
            db.fail(job["id"], str(e))
        except Exception:
            logger.exception(f"[near] 작업 실패 {job['id']} {job['kind']}")
            db.fail(job["id"], "확인하지 못했습니다. 잠시 후 다시 시도해주세요")


async def run_loop() -> None:
    """판정 워커에서만 돈다(verdict_worker.py)."""
    db.init_near_page_db()
    db.requeue_orphans()
    logger.warning("[near] 1페이지 근접 글 작업 루프 시작")
    while True:
        try:
            await run_pending()
        except Exception as e:
            logger.warning(f"[near] 루프 오류: {e}")
        await asyncio.sleep(POLL_S)
