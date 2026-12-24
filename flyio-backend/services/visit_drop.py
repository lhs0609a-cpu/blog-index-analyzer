"""
방문자 급락 원인 진단.

방문자가 정말 줄었는지 먼저 재고, 밖에서 관측할 수 있는 다섯 가지를 각각 확인한다.
  rank    검색 순위 하락      — 같은 키워드를 전에 잰 기록이 있을 때만 말할 수 있다
  index   글이 검색에 안 보임 — 전에는 보였는데 지금 안 보이는 글
  demand  검색량 감소         — 네이버 데이터랩 추이, 작년 같은 시기와 비교
  posting 새 글 감소          — RSS 발행일
  market  다른 블로그도 감소  — 블스피가 재 온 다른 블로그들의 방문자

방문자의 유입경로는 블로그 주인만 볼 수 있어 원인을 확정하지 않는다. 확인하지 못한 항목은
'문제 없음'이 아니라 unknown 이다.
"""
import asyncio
import logging
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import mean, median
from typing import Awaitable, Dict, List, Optional

import httpx

from database import near_page_db as db
from database.near_page_db import KST
from services import near_page as near

logger = logging.getLogger(__name__)

SPANS = (7, 30, 90)       # '언제부터 줄었나' 선택지(일)
BEFORE_DAYS = 28          # 줄기 전 기준 기간. 4주라 요일 구성이 고르다
DROP_PCT, DIP_PCT = -30, -15
MIN_LOSS = 10             # 하루 5명 → 3명을 급락이라 부르지 않는다
MIN_RANK_DROP = 3
DEMAND_KEYWORDS = 20
# 운영 기록에서 블로그별 변화의 사분위가 -25~+50% 로 넓다. 20개로는 아무 일이 없던 때에도
# 가운데값이 -11% 로 나왔다(2026-12-25 실측). 표본과 기준을 함께 높여 둔다.
MIN_COHORT, MARKET_PCT = 40, -15
POSTS_EACH = 6            # 최근 글·예전 글 각각 확인할 수
BUDGET_RESERVE = 300      # 새 글 감시가 쓸 하루 검색 예산은 남긴다
COLLECT_EVERY_S = 12 * 3600
LEVELS = ("strong", "possible", "clear", "unknown")


def windows(today: date, span: int) -> Dict[str, date]:
    """오늘은 아직 끝나지 않아 뺀다. 지금 = 최근 7일, 줄기 전 = span 일보다 앞선 4주."""
    return {"now_from": today - timedelta(days=7), "now_to": today - timedelta(days=1),
            "before_from": today - timedelta(days=span + BEFORE_DAYS), "before_to": today - timedelta(days=span + 1)}


def pct(now: float, before: float) -> int:
    return round((now / before - 1) * 100)


def cause(key: str, level: str, summary: str, evidence: Optional[List[Dict]] = None, todo: str = "",
          link: Optional[Dict] = None) -> Dict:
    return {"key": key, "level": level, "summary": summary, "evidence": evidence or [], "todo": todo, "link": link}


# ── 방문자 ────────────────────────────────────────────────────────

def judge_visitors(days: Dict[str, int], snapshots: Dict[str, int], usual: Optional[int], w: Dict) -> Dict:
    """days: 끝난 날의 방문자, snapshots: 그날 잰 '직전 4일 평균'. 둘 다 {YYYY-MM-DD: 수}."""
    def within(d: Dict[str, int], a: date, b: date) -> List[int]:
        return [v for k, v in d.items() if a.isoformat() <= k <= b.isoformat()]

    recent = within(days, w["now_from"], w["now_to"])
    before = within(days, w["before_from"], w["before_to"])
    averages = within(snapshots, w["before_from"], w["before_to"])
    # 하루짜리 반짝 유입이 기준을 끌어올리지 않게 가운데값을 쓴다
    base, source = ((usual, "input") if usual else (median(before), "daily") if len(before) >= 5
                    else (median(averages), "snapshot") if averages else (None, None))
    out = {"now": round(mean(recent)) if recent else None, "now_days": len(recent),
           "before": round(base) if base is not None else None, "source": source, "change": None, "state": "unknown"}
    if recent and base:
        out["change"] = pct(mean(recent), base)
        lost = base - mean(recent)
        out["state"] = ("steady" if lost < MIN_LOSS or out["change"] > DIP_PCT
                        else "drop" if out["change"] <= DROP_PCT else "dip")
    return out


async def measure_visitors(blog_id: str, usual: Optional[int], w: Dict) -> Dict:
    from database.blog_index_history_db import get_snapshots
    await record_visitors(blog_id)
    snaps = await asyncio.to_thread(get_snapshots, blog_id, 130, 400, True)
    return judge_visitors(await asyncio.to_thread(db.visitor_days, blog_id),
                          {s["day_kst"]: s["recent_avg_visitors"] for s in snaps
                           if s["recent_avg_visitors"] is not None}, usual, w)


async def record_visitors(blog_id: str) -> bool:
    """네이버 위젯은 최근 5일만 준다. 쌓아 두어야 다음에 '평소'를 말할 수 있다."""
    from routers.blogs import fetch_naver_visitor_series
    series = await fetch_naver_visitor_series(blog_id)
    today = datetime.now(KST).strftime("%Y%m%d")
    rows = [(f"{d['date'][:4]}-{d['date'][4:6]}-{d['date'][6:]}", d["count"])
            for d in series["daily"] if d["date"] < today]
    if rows:
        await asyncio.to_thread(db.save_visitor_days, blog_id, rows)
    return bool(rows)


# ── 다른 블로그 ───────────────────────────────────────────────────

def judge_market(rows: List[Dict], blog_id: str, mine: Dict, w: Dict) -> Dict:
    now, before = defaultdict(list), defaultdict(list)
    for r in rows:
        if r["blog_id"] == blog_id:
            continue
        if r["day"] >= w["now_from"].isoformat():
            now[r["blog_id"]].append(r["visitors"])
        elif w["before_from"].isoformat() <= r["day"] <= w["before_to"].isoformat():
            before[r["blog_id"]].append(r["visitors"])
    # 방문자가 적은 블로그는 몇 명 차이로 비율이 크게 튄다
    changes = [pct(mean(now[b]), median(before[b])) for b in now if b in before and median(before[b]) >= 20]
    if len(changes) < MIN_COHORT:
        return cause("market", "unknown", f"같은 기간에 비교할 다른 블로그 기록이 부족합니다({len(changes)}개).")
    mid = round(median(changes))
    text = f"같은 기간 다른 블로그 {len(changes)}개의 방문자 변화 가운데값은 {mid:+d}%입니다."
    if mid > MARKET_PCT:
        return cause("market", "clear", text)
    own = mine["change"]
    explains = own is not None and own < 0 and mid <= own / 2
    return cause("market", "strong" if explains else "possible", text,
                 todo="내 블로그만의 문제가 아닐 수 있습니다. 글을 급히 고치거나 지우지 말고 1~2주 더 지켜보세요.")


# ── 검색량 ────────────────────────────────────────────────────────

async def fetch_trends(keywords: List[str], start: date, end: date) -> Dict[str, Dict[str, float]]:
    """데이터랩 검색어 추이. {키워드: {날짜: 상대값}}. 못 읽은 키워드는 빠진다."""
    from services.rank_checker import _resolve_naver_creds
    cid, secret = _resolve_naver_creds()
    out: Dict[str, Dict[str, float]] = {}
    if not cid or not secret:
        return out
    async with httpx.AsyncClient(timeout=15) as client:
        for i in range(0, len(keywords), 5):
            group = keywords[i:i + 5]
            try:
                r = await client.post(
                    "https://openapi.naver.com/v1/datalab/search",
                    headers={"X-Naver-Client-Id": cid, "X-Naver-Client-Secret": secret},
                    json={"startDate": start.isoformat(), "endDate": end.isoformat(), "timeUnit": "date",
                          "keywordGroups": [{"groupName": k, "keywords": [k.replace(" ", "")]} for k in group]})
                r.raise_for_status()
                for row in r.json()["results"]:
                    out[row["title"]] = {d["period"]: d["ratio"] for d in row["data"]}
            except (httpx.HTTPError, ValueError, KeyError) as e:
                logger.warning(f"[drop] 데이터랩 실패: {type(e).__name__} {e}")
    return out


def trend_change(points: Dict[str, float], w: Dict, shift: int = 0) -> Optional[int]:
    """기간 하루 평균끼리 비교. 검색이 너무 적은 날은 응답에서 빠지므로 0으로 센다."""
    def daily(a: date, b: date) -> List[Optional[float]]:
        n = (b - a).days + 1
        return [points.get((a + timedelta(days=i - shift)).isoformat()) for i in range(n)]
    before, now = daily(w["before_from"], w["before_to"]), daily(w["now_from"], w["now_to"])
    if sum(v is not None for v in before) < BEFORE_DAYS / 2:
        return None
    return pct(mean(v or 0 for v in now), mean(v or 0 for v in before))


def judge_demand(keywords: List[Dict], trends: Dict[str, Dict[str, float]], w: Dict) -> Dict:
    rows = []
    for k in keywords:
        points = trends.get(k["keyword"]) or {}
        change = trend_change(points, w)
        if change is not None:
            rows.append({**k, "change": change, "last_year": trend_change(points, w, shift=364)})
    if len(rows) < 2:
        return cause("demand", "unknown", "내 글 키워드의 검색량 추이를 충분히 읽지 못했습니다.")

    def overall(field: str, items: List[Dict]) -> Optional[int]:
        # 한 키워드의 급등이 나머지의 감소를 가리지 않게 +100%에서 자른다
        total = sum(r["volume"] or 1 for r in items)
        return round(sum(min(r[field], 100) * (r["volume"] or 1) for r in items) / total) if items else None

    change = overall("change", rows)
    yearly = [r for r in rows if r["last_year"] is not None]
    last_year = overall("last_year", yearly) if len(yearly) >= len(rows) / 2 else None
    level = "strong" if change <= -25 else "possible" if change <= -12 else "clear"
    text = f"내 글 키워드 {len(rows)}개의 검색량은 검색이 많은 키워드에 무게를 두면 {change:+d}%입니다."
    if level == "clear":
        return cause("demand", level, text)
    seasonal = last_year is not None and last_year <= change / 2
    if seasonal:
        text += f" 작년 같은 시기에도 {last_year:+d}%였습니다. 해마다 이맘때 줄어드는 주제로 보입니다."
    worst = sorted(rows, key=lambda r: r["change"] * (r["volume"] or 1))[:5]
    return cause(
        "demand", level, text,
        [{"text": f"'{r['keyword']}' 검색량 {r['change']:+d}%"
                  + (f" (작년 같은 시기 {r['last_year']:+d}%)" if r["last_year"] is not None else "")}
         for r in worst if r["change"] < 0],
        "기존 글을 고쳐도 찾는 사람이 줄어든 만큼은 돌아오지 않습니다. "
        + ("다음 철에 찾을 주제를 미리 쓰세요." if seasonal else "지금 검색되는 다른 주제의 글을 더하세요."),
        {"href": "/keyword-recommend", "label": "맞춤 키워드 추천 보기"})


# ── 순위 ──────────────────────────────────────────────────────────

def past_ranks(user_id: int, blog_id: str, w: Dict) -> Dict[str, Dict]:
    """키워드별로 줄기 전에 가장 가까운 순위 기록 하나. 같은 방법(실제 검색결과)으로 잰 것만."""
    records = defaultdict(list)
    for j in db.history(user_id, blog_id):
        r = j["result"] or {}
        if j["status"] != "done":
            continue
        if j["kind"] == "compare":
            rows = [{"keyword": j["keyword"], "rank": r["rank"], "state": r["state"], "volume": None,
                     "post_title": r["mine"]["title"], "post_url": r["mine"]["url"]}]
        else:
            rows = r.get("items") or []
        for i in rows:
            if i["state"] != "unknown":
                records[i["keyword"]].append({**i, "at": j["done_at"]})
    # 며칠 사이의 흔들림을 피하려고 하루도 안 지난 기록은 비교에 쓰지 않는다
    fresh = db.iso(datetime.now(timezone.utc) - timedelta(hours=20))
    cutoff = (w["before_to"] + timedelta(days=3)).isoformat()
    out = {}
    for keyword, rows in records.items():
        rows = sorted((r for r in rows if r["at"] < fresh), key=lambda r: r["at"])
        old = [r for r in rows if r["at"] <= cutoff]
        if rows:
            out[keyword] = old[-1] if old else rows[0]
    return out


def tracker_changes(user_id: int, blog_id: str, w: Dict) -> List[Dict]:
    """순위 추적에 등록한 키워드. 재는 방법이 달라 위 기록과 섞지 않고 추적 기록끼리만 비교한다."""
    from database.rank_tracker_db import get_rank_tracker_db
    tracker = get_rank_tracker_db()
    blog = tracker.get_tracked_blog(user_id, blog_id)
    if not blog:
        return []
    by_keyword = defaultdict(list)
    for r in tracker.get_daily_ranks(blog["id"], 130):
        by_keyword[r["keyword_id"]].append(r)
    out = []
    for rows in by_keyword.values():
        before = [r for r in rows if w["before_from"].isoformat() <= r["day"] <= w["before_to"].isoformat()]
        now = [r for r in rows if r["day"] >= w["now_from"].isoformat()]
        # 하루만 밀린 것은 흔들림일 수 있어 양쪽 모두 이틀 이상 잰 것만 본다
        if len(before) < 2 or len(now) < 2:
            continue
        def mid(items):
            return median(r["rank"] or 11 for r in items)
        out.append({"keyword": rows[-1]["keyword"], "post_url": rows[-1]["post_url"],
                    "before": round(mid(before)), "now": round(mid(now)), "limit": 10})
    return out


def rank_label(rank: Optional[int], limit: int = 30) -> str:
    return f"{rank}위" if rank and rank <= limit else f"{limit}위 밖"


def judge_ranks(items: List[Dict], past: Dict[str, Dict], tracked: List[Dict]) -> Dict:
    compared = [{"keyword": i["keyword"], "post_url": past[i["keyword"]].get("post_url") or i["post_url"],
                 "before": past[i["keyword"]]["rank"] or 31, "now": i["rank"] or 31, "limit": 30,
                 "at": past[i["keyword"]]["at"]}
                for i in items if i["state"] != "unknown" and i["keyword"] in past]
    names = {near.pc.squash(c["keyword"]) for c in compared}
    compared += [t for t in tracked if near.pc.squash(t["keyword"]) not in names]
    # 원래 순위 밖이던 키워드로는 내려갔는지 알 수 없다
    compared = [c for c in compared if c["before"] <= c["limit"]]
    if not compared:
        measured = [i for i in items if i["rank"]]
        text = "전에 잰 순위 기록이 없어 내려갔는지 비교할 수 없습니다."
        if measured:
            text += " 이번에 잰 순위를 저장했으니 다음 진단부터 비교합니다."
        return cause("rank", "unknown", text,
                     [{"text": f"'{i['keyword']}' 지금 {i['rank']}위", "url": i["post_url"]} for i in measured[:5]])
    drops = [c for c in compared if c["now"] - c["before"] >= MIN_RANK_DROP]
    # 1페이지를 벗어난 하락이 방문자에 가장 크게 남는다
    drops.sort(key=lambda c: (not (c["before"] <= near.PAGE1 < c["now"]), c["before"]))
    if not drops:
        level = "clear" if len(compared) >= 3 else "unknown"
        text = f"전에 잰 기록이 있는 키워드 {len(compared)}개는 순위가 크게 내려가지 않았습니다."
        return cause("rank", level, text + ("" if level == "clear" else " 비교한 수가 적어 단정할 수 없습니다."))
    left = sum(c["before"] <= near.PAGE1 < c["now"] for c in drops)
    level = "strong" if left >= 2 and len(drops) >= len(compared) / 2 else "possible"
    text = f"비교한 키워드 {len(compared)}개 중 {len(drops)}개의 순위가 내려갔습니다."
    if left:
        text += f" {left}개는 1페이지에서 빠졌습니다."
    return cause(
        "rank", level, text,
        [{"text": f"'{c['keyword']}' {rank_label(c['before'], c['limit'])} → {rank_label(c['now'], c['limit'])}",
          "url": c["post_url"]} for c in drops[:6]],
        "내려간 글을 지금 1페이지 글과 비교해 빠진 내용부터 채우세요.",
        {"href": "/near-page", "keyword": drops[0]["keyword"], "label": f"'{drops[0]['keyword']}' 고칠 점 보기"})


async def measure_ranks(blog_id: str, pool: List[Dict], past: Dict[str, Dict], count: int) -> List[Dict]:
    """전에 순위가 있던 키워드를 먼저, 남는 자리는 지금 유입이 있을 만한 키워드로."""
    known = sorted((p for p in past.values() if p["rank"]), key=lambda p: p["rank"])
    seen = {near.pc.squash(p["keyword"]) for p in known}
    todo = (known + [k for k in pool if near.pc.squash(k["keyword"]) not in seen])[:count]
    items, fails = [], 0
    for c in todo:
        await near._yield_to_verdicts()
        item = await near.measure_item(c, blog_id)
        items.append(item)
        fails = fails + 1 if item["state"] == "unknown" else 0
        if fails >= near.MAX_FAILS:
            break
    return items


# ── 글 노출 ───────────────────────────────────────────────────────

def pick_posts(posts: List[Dict], found_before: set, today: date, span: int) -> List[Dict]:
    """최근 글 / 예전 글 / 전에 보였던 글. 올린 지 하루가 안 된 글은 아직 안 잡혔을 수 있어 뺀다."""
    limit = datetime.now(timezone.utc) - timedelta(hours=24)
    border = today - timedelta(days=span)
    rows = [{**p, "new": p["published"].astimezone(KST).date() >= border, "was_found": p["log_no"] in found_before}
            for p in posts if p["published"] <= limit]
    lost_check = [p for p in rows if p["was_found"]][:POSTS_EACH]
    picked = lost_check + [p for p in rows if p["new"]][:POSTS_EACH] + [p for p in rows if not p["new"]][:POSTS_EACH]
    return list({p["log_no"]: p for p in picked}.values())


def judge_index(rows: List[Dict]) -> Dict:
    """rows: [{title, url, new, was_found, found}] found=None 은 확인 실패."""
    seen = [r for r in rows if r["found"] is not None]
    if len(seen) < 3:
        return cause("index", "unknown", "글이 검색에 나오는지 충분히 확인하지 못했습니다.")
    had = [r for r in seen if r["was_found"]]
    lost = [r for r in had if not r["found"]]
    todo = ("안 보이는 글을 네이버에서 제목 그대로 검색해 직접 확인하세요. 정말 안 나오면 같은 문장이나 사진을 "
            "다른 글에도 썼는지, 홍보 링크가 많은지 살펴보세요. 글을 지우고 다시 올리는 것은 마지막에 하세요.")
    link = {"href": "/blog-check", "label": "글별 노출 확인하기"}
    evidence = [{"text": r["title"], "url": r["url"]} for r in lost[:6]]
    if lost:
        text = f"전에 검색에 나오던 글 {len(had)}개 중 {len(lost)}개가 지금은 제목으로 검색해도 나오지 않습니다."
        return cause("index", "strong" if len(lost) >= 2 and len(lost) >= len(had) * 0.3 else "possible",
                     text, evidence, todo, link)
    new, old = [r for r in seen if r["new"]], [r for r in seen if not r["new"]]
    if len(new) >= 3 and len(old) >= 3:
        rate_new, rate_old = (sum(r["found"] for r in g) / len(g) for g in (new, old))
        if rate_old >= 0.6 and rate_old - rate_new >= 0.4:
            return cause(
                "index", "strong" if rate_new <= 0.25 else "possible",
                f"예전 글은 {len(old)}개 중 {sum(r['found'] for r in old)}개가 검색에 나오는데, "
                f"최근 글은 {len(new)}개 중 {sum(r['found'] for r in new)}개만 나옵니다.",
                [{"text": r["title"], "url": r["url"]} for r in new if not r["found"]][:6], todo, link)
    found = sum(r["found"] for r in seen)
    if found >= len(seen) * 0.7:
        return cause("index", "clear", f"확인한 글 {len(seen)}개 중 {found}개가 제목 검색에 나옵니다.")
    # 제목 검색에 안 나오는 글은 평소에도 흔하다. 전과 달라졌다는 근거가 없으면 원인이라 하지 않는다
    return cause("index", "unknown",
                 f"확인한 글 {len(seen)}개 중 {found}개만 제목 검색에 나옵니다. "
                 "다만 원래 안 나오던 글인지 알 수 없어 이번 감소의 원인이라고 말할 수 없습니다.",
                 [{"text": r["title"], "url": r["url"]} for r in seen if not r["found"]][:6], "", link)


async def measure_posts(user_id: int, blog_id: str, posts: List[Dict], today: date, span: int) -> List[Dict]:
    from database import post_watch_db
    from services.post_watch import CHECK_SPACING_SECONDS, DAILY_API_CAP, check_post_indexed

    found_before = {p["log_no"] for j in db.history(user_id, blog_id, kinds=("drop",)) if j["status"] == "done"
                    for p in j["result"].get("posts", []) if p["found"]}
    for p in posts:
        if await asyncio.to_thread(post_watch_db.observed_status, blog_id, p["log_no"]) == "indexed":
            found_before.add(p["log_no"])

    async def look(client, p) -> Optional[bool]:
        if await asyncio.to_thread(post_watch_db.budget_used_today) >= DAILY_API_CAP - BUDGET_RESERVE:
            return None
        found, _, error = await check_post_indexed(p["title"], blog_id, p["log_no"], client)
        await asyncio.sleep(CHECK_SPACING_SECONDS)
        # 결과 화면을 제대로 읽었는데 없을 때만 '안 나옴'이다. 차단·오류는 확인 실패
        return True if found else False if error and set(error.split(";")) == {"serp_not_found"} else None

    out = []
    async with httpx.AsyncClient(timeout=15) as client:
        for p in pick_posts(posts, found_before, today, span):
            found = await look(client, p)
            if found is False and p["was_found"]:
                found = await look(client, p)       # '사라졌다'는 말은 두 번 확인하고 한다
            out.append({k: p[k] for k in ("log_no", "title", "url", "new", "was_found")} | {"found": found})
    return out


# ── 발행 ──────────────────────────────────────────────────────────

async def post_dates(blog_id: str) -> tuple:
    """(발행일 목록, 처음 글까지 다 읽었는지). 최근 600개면 기준 기간을 거의 다 덮는다."""
    from services.posting_history import fetch_posting_history
    h = await fetch_posting_history(blog_id, max_pages=20)
    days = [date.fromisoformat(d["date"]) for d in h["daily"] for _ in range(d["count"])]
    return days, h["collected"] >= (h["total_posts"] or 0)


def judge_posting(days: List[date], complete: bool, today: date, span: int, w: Dict) -> Dict:
    if not days:
        return cause("posting", "unknown", "글의 발행일을 읽지 못했습니다.")
    # 다 못 읽었으면 읽은 가장 오래된 글까지만 기준 기간으로 친다
    start = w["before_from"] if complete else max(w["before_from"], min(days))
    length = (w["before_to"] - start).days + 1
    if length < 7:
        return cause("posting", "unknown", "글이 많아 예전 발행 수까지 읽지 못했습니다.")
    before = sum(start <= d <= w["before_to"] for d in days) / length * 7
    now = sum(d >= today - timedelta(days=span) for d in days) / span * 7
    text = f"새 글이 일주일에 {before:.1f}개에서 {now:.1f}개로 바뀌었습니다."
    if before * span / 7 >= 2 and now <= before / 2:
        return cause("posting", "possible", text, todo="새 글로 들어오던 방문이 줄었을 수 있습니다. 예전 발행 간격을 다시 맞춰 보세요.",
                     link={"href": "/keyword-recommend", "label": "쓸 만한 키워드 보기"})
    return cause("posting", "clear", text)


# ── 결론 ──────────────────────────────────────────────────────────

NAMES = {"rank": "검색 순위 하락", "index": "검색에 안 나오는 글", "demand": "검색량 감소",
         "posting": "새 글 감소", "market": "다른 블로그도 함께 감소"}


def conclude(visitors: Dict, causes: List[Dict]) -> Dict:
    causes = sorted(causes, key=lambda c: LEVELS.index(c["level"]))
    for c in causes:
        c["title"] = NAMES[c["key"]]
    strong = [c["title"] for c in causes if c["level"] == "strong"]
    possible = [c["title"] for c in causes if c["level"] == "possible"]
    unknown = sum(c["level"] == "unknown" for c in causes)
    if visitors["state"] == "steady":
        head = "평소와 비교해 뚜렷하게 줄지 않았습니다"
        body = "아래 항목 중 의심되는 것이 있다면 줄어들기 전에 미리 살펴보세요." if strong or possible else ""
    elif strong:
        head = f"가장 의심되는 원인: {', '.join(strong)}"
        body = "근거를 확인하고 위에서부터 하나씩 해 보세요."
    elif possible:
        head = f"뚜렷한 원인은 없고, 의심되는 것은 {', '.join(possible)}입니다"
        body = "근거가 약하니 며칠 뒤 다시 진단해 보세요."
    else:
        head = "확인한 범위에서는 원인을 찾지 못했습니다"
        body = ("네이버 블로그 앱의 통계 → 유입분석에서 어디서 온 방문이 줄었는지 보세요. "
                "홈피드, 이웃, 외부 링크로 온 방문은 밖에서 잴 수 없습니다.")
    if unknown:
        body = f"{body} 확인하지 못한 항목이 {unknown}개 있습니다.".strip()
    return {"headline": head, "body": body, "causes": causes}


async def _safe(key: str, work: Awaitable[Dict]) -> Dict:
    """한 항목이 실패해도 나머지 진단은 보여 준다."""
    try:
        return await work
    except Exception:
        logger.exception(f"[drop] {key} 확인 실패")
        return cause(key, "unknown", "확인하지 못했습니다. 잠시 후 다시 진단해 주세요.")


async def run_drop(job: Dict) -> None:
    from database.blog_index_history_db import visitor_points
    from services.keyword_verdict import resolve_my_blog_id
    from services.post_watch import clean_title, extract_log_no

    span, usual = job["params"]["span"], job["params"].get("usual")
    blog_id, moved_from = await resolve_my_blog_id(job["blog_id"])
    today = datetime.now(KST).date()
    w = windows(today, span)
    raw = await near._posts(blog_id)
    if not raw:
        raise near.JobError("최근 글을 읽지 못했습니다. 블로그 주소와 공개 설정을 확인해주세요")
    posts = [{"log_no": extract_log_no(p["link"], blog_id), "title": clean_title(p["title"]),
              "url": re.sub(r"\?.*$", "", p["link"]), "published": p["pubDate"]} for p in raw if p.get("pubDate")]
    posts = [p for p in posts if p["log_no"]]

    result: Dict = {"steps": [], "moved_from": moved_from}

    def step(name: str) -> None:
        result["steps"].append(name)
        db.save_result(job["id"], result, blog_id)

    db.save_result(job["id"], result, blog_id)
    visitors = await measure_visitors(blog_id, usual, w)
    result["visitors"] = visitors
    step("visitors")

    async def keywords() -> List[Dict]:
        pool = await near.keyword_pool(raw, blog_id)
        # 지금 검색에 걸려 있을 만한 키워드부터, 검색이 많은 순서
        return sorted(pool, key=lambda k: ((k.get("hint") or 99) > near.PAGE1, k.get("hint") is None, -(k["volume"] or 0)))
    pool_task = asyncio.create_task(keywords())

    async def ranks() -> Dict:
        past = await asyncio.to_thread(past_ranks, job["user_id"], blog_id, w)
        result["items"] = await measure_ranks(blog_id, await pool_task, past, job["size"])
        tracked = await asyncio.to_thread(tracker_changes, job["user_id"], blog_id, w)
        return judge_ranks(result["items"], past, tracked)

    async def demand() -> Dict:
        targets = [{"keyword": k["keyword"], "volume": k["volume"]} for k in await pool_task if k["volume"]]
        trends = await fetch_trends([t["keyword"] for t in targets[:DEMAND_KEYWORDS]],
                                    w["before_from"] - timedelta(days=364), w["now_to"])
        return judge_demand(targets[:DEMAND_KEYWORDS], trends, w)

    async def index() -> Dict:
        result["posts"] = await measure_posts(job["user_id"], blog_id, posts, today, span)
        return judge_index(result["posts"])

    async def market() -> Dict:
        return judge_market(await asyncio.to_thread(visitor_points, w["before_from"].isoformat()), blog_id, visitors, w)

    async def posting() -> Dict:
        return judge_posting(*await post_dates(blog_id), today, span, w)

    async def run(key: str, work: Awaitable[Dict]) -> Dict:
        out = await _safe(key, work)
        step(key)
        return out

    causes = await asyncio.gather(run("rank", ranks()), run("index", index()), run("demand", demand()),
                                  run("posting", posting()), run("market", market()))
    if visitors["now"] is None and all(c["level"] == "unknown" for c in causes):
        raise near.JobError("네이버에서 정보를 읽지 못했습니다. 잠시 후 다시 시도해주세요")
    result.update(conclude(visitors, causes), span=span,
                  period={k: v.isoformat() for k, v in w.items()})
    db.save_result(job["id"], result, blog_id, done=True)


# ── 방문자 적재 ───────────────────────────────────────────────────

async def collect_loop() -> None:
    """진단했거나 감시 중인 블로그의 방문자를 쌓는다. 블로그당 가벼운 요청 한 번."""
    from database import post_watch_db
    while True:
        try:
            ids = set(await asyncio.to_thread(db.recent_blog_ids))
            try:
                ids |= set(await asyncio.to_thread(post_watch_db.list_active_blog_ids))
            except Exception as e:
                logger.warning(f"[drop] 감시 블로그 목록 실패: {e}")
            saved = 0
            for blog_id in sorted(ids):
                saved += await record_visitors(blog_id)
                await asyncio.sleep(1)
            logger.warning(f"[drop] 방문자 적재 {saved}/{len(ids)}")
        except Exception:
            logger.exception("[drop] 방문자 적재 실패")
        await asyncio.sleep(COLLECT_EVERY_S)
