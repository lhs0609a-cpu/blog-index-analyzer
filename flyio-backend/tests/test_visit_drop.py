# -*- coding: utf-8 -*-
"""
방문자 급락 진단 테스트. 네트워크를 쓰지 않는다.

실행: python flyio-backend/tests/test_visit_drop.py
"""
import asyncio
import os
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
_tmp = tempfile.mkdtemp()
os.environ["NEAR_PAGE_DB_PATH"] = os.path.join(_tmp, "near.db")
os.environ["POST_WATCH_DB_PATH"] = os.path.join(_tmp, "watch.db")
os.environ["INDEX_HISTORY_DB_PATH"] = os.path.join(_tmp, "index.db")
os.environ["DATABASE_PATH"] = os.path.join(_tmp, "rank.db")
os.environ["DATA_DIR"] = _tmp

from database import blog_index_history_db, near_page_db as db, post_watch_db  # noqa: E402
from database.subscription_db import PLAN_LIMITS  # noqa: E402
from services import keyword_verdict as kv  # noqa: E402
from services import near_page as np  # noqa: E402
from services import visit_drop as vd  # noqa: E402

failures = []


def check(name, cond, detail=''):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f'  — {detail}' if detail else ''))
    if not cond:
        failures.append(name)


print("저장소")
with sqlite3.connect(db.DB_PATH) as c:      # 배포된 옛 테이블에는 params 칸이 없다
    c.executescript(db._SCHEMA)
    c.execute("INSERT INTO near_jobs (id, user_id, blog_id, kind, created_at) VALUES ('old', 5, 'me', 'scan', ?)", (db.iso(),))
db.init_near_page_db()
db.init_near_page_db()
check("옛 테이블에 칸을 더해도 기존 작업이 남는다", db.get_job("old")["params"] is None)
db.fail("old", "x")
blog_index_history_db.init_index_history_db()
post_watch_db.init_post_watch_db()

T = date(2026, 12, 24)
w = vd.windows(T, 7)
check("기간: 최근 7일과 그 앞 4주", (w["now_from"], w["now_to"], w["before_from"], w["before_to"])
      == (date(2026, 12, 17), date(2026, 12, 23), date(2026, 11, 19), date(2026, 12, 16)))
d = lambda n: (T - timedelta(days=n)).isoformat()  # noqa: E731

print("방문자")
now = {d(i): 50 for i in range(1, 5)}
base = {d(i): 100 for i in range(8, 20)}
v = vd.judge_visitors({**now, **base}, {}, None, w)
check("100 → 50 은 급락", (v["state"], v["change"], v["source"]) == ("drop", -50, "daily"), str(v))
check("하루 반짝 유입은 기준을 올리지 않는다", vd.judge_visitors({**now, **{d(i): 52 for i in range(8, 20)}, d(9): 9000}, {}, None, w)["state"] == "steady")
check("20% 감소는 급락이 아니라 감소", vd.judge_visitors({**now, **{d(i): 63 for i in range(8, 20)}}, {}, None, w)["state"] == "dip")
check("몇 명 차이는 급락이 아니다", vd.judge_visitors({d(1): 3, **{d(i): 9 for i in range(8, 20)}}, {}, None, w)["state"] == "steady")
check("매일 기록이 없으면 분석 때 잰 평균", vd.judge_visitors(now, {d(12): 90}, None, w)["source"] == "snapshot")
check("직접 넣은 값이 우선", vd.judge_visitors({**now, **base}, {}, 200, w)["change"] == -75)
v0 = vd.judge_visitors(now, {}, None, w)
check("기준이 없으면 모른다고 한다", v0["state"] == "unknown" and v0["now"] == 50)

print("다른 블로그")
def cohort(n, before, after):
    return [r for i in range(n) for r in ({"blog_id": f"b{i}", "day": d(12), "visitors": before},
                                          {"blog_id": f"b{i}", "day": d(2), "visitors": after})]
check("함께 줄었으면 원인 후보", vd.judge_market(cohort(50, 100, 70), "me", v, w)["level"] == "strong")
check("나만 줄었다", vd.judge_market(cohort(50, 100, 101), "me", v, w)["level"] == "clear")
check("조금 줄었으면 의심", vd.judge_market(cohort(50, 100, 82), "me", v, w)["level"] == "possible")
check("표본이 적으면 모름", vd.judge_market(cohort(5, 100, 10), "me", v, w)["level"] == "unknown")
check("내 블로그는 빼고 센다", vd.judge_market(cohort(40, 100, 50), "b0", v, w)["level"] == "unknown")

print("검색량")
def trend(before, after, last_before=None, last_after=None):
    p = {d(i): (after if i <= 7 else before) for i in range(1, 36)}
    if last_before is not None:
        p.update({d(i + 364): (last_after if i <= 7 else last_before) for i in range(1, 36)})
    return p
ks = [{"keyword": k, "volume": n} for k, n in (("큰", 9000), ("작은", 10), ("셋", 10))]
j = vd.judge_demand(ks, {"큰": trend(10, 5), "작은": trend(10, 40), "셋": trend(10, 10)}, w)
check("검색 많은 키워드가 줄면 원인", j["level"] == "strong" and "'큰'" in j["evidence"][0]["text"], j["summary"])
j = vd.judge_demand(ks, {k["keyword"]: trend(10, 5, 10, 5) for k in ks}, w)
check("작년에도 줄었으면 계절로 설명", "해마다" in j["summary"], j["summary"])
j = vd.judge_demand(ks, {k["keyword"]: trend(10, 5, 10, 11) for k in ks}, w)
check("작년에는 안 줄었으면 계절이라 하지 않는다", "해마다" not in j["summary"])
check("그대로면 이상 없음", vd.judge_demand(ks, {k["keyword"]: trend(10, 10) for k in ks}, w)["level"] == "clear")
check("추이를 못 읽으면 모름", vd.judge_demand(ks, {}, w)["level"] == "unknown")
check("검색이 거의 없는 말은 판단하지 않는다", vd.trend_change({d(10): 1.0}, w) is None)

print("순위")
def item(k, rank, state="page1"):
    return {"keyword": k, "rank": rank, "state": state, "post_url": f"u/{k}", "post_title": k, "volume": 1}
past = {k: {**item(k, r), "at": "2026-12-01T00:00:00Z"} for k, r in (("가", 2), ("나", 5), ("다", 8))}
j = vd.judge_ranks([item("가", 14), item("나", None, "out"), item("다", 8)], past, [])
check("1페이지에서 둘 빠지면 강한 근거", j["level"] == "strong" and j["evidence"][0]["text"] == "'가' 2위 → 14위", str(j["evidence"]))
check("30위 밖으로 표시", j["evidence"][1]["text"].endswith("30위 밖"))
check("고치러 갈 키워드를 넘긴다", j["link"]["keyword"] == "가")
check("그대로면 이상 없음", vd.judge_ranks([item("가", 3), item("나", 4), item("다", 9)], past, [])["level"] == "clear")
check("확인 못 한 순위는 하락이 아니다", vd.judge_ranks([item("가", None, "unknown")], past, [])["level"] == "unknown")
check("기록이 없으면 하락을 말하지 않는다", vd.judge_ranks([item("라", 25, "far")], {}, [])["level"] == "unknown")
check("원래 순위 밖이던 키워드는 비교하지 않는다",
      vd.judge_ranks([item("가", None, "out")], {"가": {**item("가", None, "out"), "at": "x"}}, [])["level"] == "unknown")
j = vd.judge_ranks([], {}, [{"keyword": "추적", "post_url": "u", "before": 3, "now": 11, "limit": 10}])
check("순위 추적 기록도 쓴다", j["evidence"][0]["text"] == "'추적' 3위 → 10위 밖", str(j["evidence"]))

print("글 노출")
def post(new, was, found):
    return {"title": "t", "url": "u", "new": new, "was_found": was, "found": found}
check("보이던 글이 사라지면 원인", vd.judge_index([post(False, True, False)] * 2 + [post(False, True, True)])["level"] == "strong")
check("하나면 의심", vd.judge_index([post(False, True, False)] + [post(False, True, True)] * 5)["level"] == "possible")
check("최근 글만 안 보이면 원인", vd.judge_index([post(True, False, False)] * 4 + [post(False, False, True)] * 4)["level"] == "strong")
j = vd.judge_index([post(True, False, False)] * 4 + [post(False, False, False)] * 4)
check("원래 안 보였을 수 있으면 원인이라 하지 않는다", j["level"] == "unknown" and "원인이라고 말할 수 없습니다" in j["summary"])
check("확인 실패는 '안 나옴'이 아니다", vd.judge_index([post(True, True, None)] * 6)["level"] == "unknown")

print("발행")
def pubs(*ago):
    return [T - timedelta(days=n) for n in ago]
check("발행이 끊기면 의심", vd.judge_posting(pubs(*range(8, 36, 2)), True, T, 7, w)["level"] == "possible")
check("꾸준하면 이상 없음", vd.judge_posting(pubs(*range(1, 36, 2)), True, T, 7, w)["level"] == "clear")
check("일주일에 한 번 쓰는 블로그의 빈 주는 문제 삼지 않는다", vd.judge_posting(pubs(8, 15, 22, 29), True, T, 7, w)["level"] == "clear")
check("읽은 글이 기준 기간을 못 덮으면 모름", vd.judge_posting(pubs(*([1] * 40 + [9] * 10)), False, T, 7, w)["level"] == "unknown")

print("끝까지 실행")
today = datetime.now(db.KST).date()
state = {"rank": 3, "found": True, "visitors": 100, "posts": True}


async def fake_serp(keyword, **_):
    rows = [{"rank": i, "blog_id": f"top{i}", "post_title": "t", "post_url": f"https://blog.naver.com/top{i}/{i}"} for i in range(1, 31)]
    if state["rank"]:
        rows[state["rank"] - 1].update(blog_id="me", post_title="내 글", post_url="https://blog.naver.com/me/100")
    return {"ok": True, "parse_mode": "list", "rows": rows}


async def same_id(raw):
    return raw, None


async def fake_posts(_):
    if not state["posts"]:
        return []
    return [{"title": f"제주도 렌터카 예약 후기 {i}", "link": f"https://blog.naver.com/me/{100 + i}?fromRss=true",
             "pubDate": datetime.now(timezone.utc) - timedelta(days=3 * i + 2)} for i in range(12)]


async def fake_pool(posts, blog_id):
    return [{"keyword": f"키워드{i}", "volume": 900, "hint": 2, "post_title": "x", "post_url": "u"} for i in range(5)]


async def fake_series(_):
    days = [today - timedelta(days=i) for i in range(4, -1, -1)]
    return {"daily": [{"date": x.strftime("%Y%m%d"), "count": state["visitors"]} for x in days]}


async def fake_check(title, blog_id, log_no, client):
    return (True, None, None) if state["found"] else (None, None, "serp_not_found;serp_not_found")


async def no_wait():
    pass


async def no_trend(*_):
    return {}

from routers import blogs  # noqa: E402
from services import post_watch  # noqa: E402
kv.serp_snapshot, kv.resolve_my_blog_id = fake_serp, same_id
np._posts, np.keyword_pool, np._yield_to_verdicts = fake_posts, fake_pool, no_wait
blogs.fetch_naver_visitor_series, post_watch.check_post_indexed = fake_series, fake_check
post_watch.CHECK_SPACING_SECONDS, vd.fetch_trends = 0, no_trend


async def fake_dates(_):
    return [today - timedelta(days=3 * i) for i in range(12)], True

vd.post_dates = fake_dates


def run():
    job = db.add_job(7, "me", "drop", None, 4, 99, {"span": 7, "usual": None})
    asyncio.run(np.run_pending())
    return db.get_job(job["id"])


def level(job, key):
    return next(c["level"] for c in job["result"]["causes"] if c["key"] == key)

r1 = run()
check("첫 진단은 순위 하락을 말하지 않는다", r1["status"] == "done" and level(r1, "rank") == "unknown", str(r1["error"]))
check("오늘 방문자는 저장하지 않는다", today.isoformat() not in db.visitor_days("me") and len(db.visitor_days("me")) == 4)
with sqlite3.connect(db.DB_PATH) as c:      # 열흘 전에 진단했던 것으로
    old = db.iso(datetime.now(timezone.utc) - timedelta(days=10))
    c.execute("UPDATE near_jobs SET created_at = ?, done_at = ? WHERE id = ?", (old, old, r1["id"]))
db.save_visitor_days("me", [((today - timedelta(days=i)).isoformat(), 100) for i in range(8, 20)])
state.update(rank=17, found=False, visitors=40)
r2 = run()
check("두 번째 진단: 급락 + 순위 + 노출", (r2["result"]["visitors"]["state"], level(r2, "rank"), level(r2, "index"))
      == ("drop", "strong", "strong"), str(r2["result"]["causes"])[:300])
check("강한 원인이 맨 위", r2["result"]["causes"][0]["level"] == "strong" and "검색 순위 하락" in r2["result"]["headline"], r2["result"]["headline"])
check("진단 순위를 1페이지 근접 글도 직전 순위로 쓴다", np.last_measure(7, "me", "키워드0")["rank"] == 17)
check("못 잰 항목 수를 말한다", "확인하지 못한 항목이" in r2["result"]["body"])
state["posts"] = False
r3 = run()
check("글을 못 읽으면 이유를 말하고 횟수를 돌려준다", r3["status"] == "failed" and "읽지 못했습니다" in r3["error"])
check("적재 대상 블로그", db.recent_blog_ids() == ["me"])

print("플랜")
for f in ("visit_drop_keywords", "visit_drop_daily"):
    x = [PLAN_LIMITS[p][f] for p in PLAN_LIMITS]
    check(f"{f} {x}", all(n > 0 for n in x) and x == sorted(x))

print("\n실패:", ", ".join(failures) or "없음")
sys.exit(bool(failures))
