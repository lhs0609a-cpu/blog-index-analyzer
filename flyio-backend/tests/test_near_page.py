# -*- coding: utf-8 -*-
"""
1페이지 근접 글 찾기·비교 테스트. 네트워크를 쓰지 않는다.

실행: python flyio-backend/tests/test_near_page.py
"""
import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
_tmp = tempfile.mkdtemp()
os.environ["NEAR_PAGE_DB_PATH"] = os.path.join(_tmp, "near.db")
os.environ["DATA_DIR"] = _tmp

from database import near_page_db as db  # noqa: E402
from database.subscription_db import PLAN_LIMITS  # noqa: E402
from services import keyword_verdict as kv  # noqa: E402
from services import near_page as np  # noqa: E402
from services import post_compare as pc  # noqa: E402

failures = []


def check(name, cond, detail=''):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f'  — {detail}' if detail else ''))
    if not cond:
        failures.append(name)


db.init_near_page_db()

print("순위 구간")
for rank, depth, want in [(1, 30, "page1"), (10, 30, "page1"), (11, 30, "near"), (20, 30, "near"),
                          (21, 30, "far"), (None, 30, "out"), (None, 12, "unknown")]:
    check(f"{rank}위/읽은 깊이 {depth} → {want}", np.classify(rank, depth) == want)

print("잴 순서")
items = [{"keyword": k, "volume": v, "hint": h, "post_title": k} for k, v, h in
         [("이미1위", 900, 1), ("근처", 100, 14), ("모름", 5000, None), ("수요없음", 0, 12), ("근처큰", 700, 9), ("못잼", None, 11)]]
check("근접 후보 먼저, 검색량 0 제외", [i["keyword"] for i in np.order_candidates(items, 9)]
      == ["근처큰", "근처", "모름", "이미1위", "못잼"])
check("개수 제한", len(np.order_candidates(items, 2)) == 2)
same_post = [{"keyword": f"k{i}", "volume": 100 - i, "hint": 12, "post_title": "A" if i < 4 else "B"} for i in range(5)]
check("한 글이 자리를 독차지하지 않는다", [i["keyword"] for i in np.order_candidates(same_post, 3)] == ["k0", "k1", "k4"])

title = "실업급여 신청 방법 2026, 고용24 구직신청부터 1차 실업인정까지"
check("제목 단어로 띄어쓰기 복원", np.spaced("실업급여신청방법", np.title_words(title)) == "실업급여 신청 방법")
check("조사를 뗀 말도 쓴다", np.spaced("실업급여구직신청", np.title_words(title)) == "실업급여 구직신청")
check("제목에 없는 말이 섞이면 버린다", np.spaced("실업급여모의계산", np.title_words(title)) is None)
pool = np.build_pool([{"title": title, "link": "u"}],
                     {"실업급여신청방법": 9000, "실업급여모의계산": 9000, "실업급여구직신청": 5, "신청": 99999})
got = {i["keyword"]: i["volume"] for i in pool}
check("검색되는 연관 키워드만 더한다", got.get("실업급여 신청 방법") == 9000
      and not any("모의" in k or k in ("신청", "실업급여 구직신청") for k in got), str(got))


def html(title, paras, heads=(), images=0, extra="", date="2026. 12. 1. 10:00"):
    body = "".join(f'<div class="se-component se-quotation"><p>{h}</p></div>' for h in heads)
    body += "".join(f'<p class="se-text-paragraph">{p}</p>' for p in paras)
    body += '<img class="se-image-resource">' * images + extra
    return (f'<div class="se-title-text">{title}</div><p class="blog_date">{date}</p>'
            f'<div class="se-main-container">{body}</div>')


print("글 읽기")
p = pc.parse_post(html("제목", ["가" * 50, "나" * 50], ["소제목", "아주 긴 인용문" * 10], 3,
                       '<div class="se-placesMap">서울시 주소</div>'), pc.datetime(2026, 12, 24, tzinfo=pc.KST))
check("사진·지도·날짜", (p["images"], p["maps"], p["age_days"]) == (3, 1, 23), str(p["age_days"]))
check("긴 인용은 소제목이 아니다", p["headings"] == ["소제목"])
check("지도 주소는 본문이 아니다", "서울시" not in p["text"])
check("본문 없는 페이지는 None", pc.parse_post("<html><body>삭제된 글</body></html>") is None)

print("비교")
top_text = ["전세보증보험 가입조건을 정리합니다. 확정일자를 먼저 받으세요. 확정일자가 없으면 확정일자는 나중에 받습니다. "
            "보면 압니다. 이것을 보면 됩니다." + "설명문장입니다" * 100]
tops = [{**pc.parse_post(html(f"전세보증보험 가입조건 {i}", top_text, ["확정일자 받기", "보증료"], 10)),
         "url": f"https://blog.naver.com/top{i}/{i}"} for i in range(4)]
mine = {**pc.parse_post(html("집 구한 이야기", ["안녕하세요 " + "일상글입니다" * 40], (), 2)), "url": "https://blog.naver.com/me/1"}
r = pc.compare(mine, tops, "전세보증보험 가입조건")
fields = [a["field"] for a in r["actions"]]
check("제목·빠진 내용·첫 문단·분량·소제목·사진",
      fields == ["title", "topics", "intro", "length", "heading_count", "images"], str(fields))
terms = [t["term"] for t in r["topics"]]
check("명사만 뽑는다", "확정일자" in terms and "보면" not in terms, str(terms))
same = pc.compare(tops[0], tops[1:], "전세보증보험 가입조건")
check("차이가 없으면 조언도 없다", same["actions"] == [], str(same["actions"]))
longer = pc.compare({**tops[0], "length": 99999, "images": 99}, tops[1:], "전세보증보험 가입조건")
check("더 많은 것은 지적하지 않는다", longer["actions"] == [])
old = pc.compare({**tops[0], "heading_count": None}, tops[1:], "전세보증보험 가입조건")
check("구 에디터 글의 소제목은 비교하지 않는다", all(m["field"] != "heading_count" for m in old["metrics"]))

print("작업 저장소")
a = db.add_job(1, "me", "scan", None, 3, 1)
check("한도 안", a is not None)
check("한도 초과는 None", db.add_job(1, "me", "scan", None, 3, 1) is None)
check("다른 회원은 별개", db.add_job(2, "me", "scan", None, 3, 1) is not None)
db.fail(a["id"], "x")
check("실패는 횟수를 돌려준다", db.used_today(1, "scan") == 0)
j = db.claim()
check("claim 은 대기 작업을 실행 중으로", j["user_id"] == 2 and j["status"] == "running")
db.requeue_orphans()
check("끊긴 작업은 한 번 더", db.get_job(j["id"])["status"] == "queued")
db.claim()
db.requeue_orphans()
check("두 번 끊기면 실패", db.get_job(j["id"])["status"] == "failed")

print("실행")
state = {"rank": 14, "ok": True, "text": "처음"}


async def fake_serp(keyword, **_):
    if not state["ok"]:
        return {"ok": False, "rows": [], "error": "serp_unavailable"}
    rows = [{"rank": i, "blog_id": f"top{i}", "post_title": f"t{i}", "post_url": f"https://blog.naver.com/top{i}/{i}"}
            for i in range(1, 31)]
    if state["rank"]:
        rows[state["rank"] - 1].update(blog_id="me", post_title="내 글", post_url="https://blog.naver.com/me/777")
    return {"ok": True, "parse_mode": "list", "rows": rows}


async def same_id(raw):
    return raw, None


async def fake_posts(_):
    return [{"title": "제주도 렌터카 예약", "link": "https://blog.naver.com/me/777"}]


async def fake_candidates(posts, blog_id, count):
    return [{"keyword": "제주도렌터카", "volume": 900, "post_title": "x", "post_url": "u"}] * min(count, 5)


async def fake_fetch(client, url):
    if "/me/" in url:
        return {**mine, "url": url, "text": state["text"]}
    return {**tops[0], "url": url}


async def no_wait():
    pass

kv.serp_snapshot, kv.resolve_my_blog_id = fake_serp, same_id
np._posts, np._candidates, np._yield_to_verdicts, pc.fetch_post = fake_posts, fake_candidates, no_wait, fake_fetch


def run(kind, keyword=None):
    job = db.add_job(7, "me", kind, keyword, 5, 99)
    asyncio.run(np.run_pending())
    return db.get_job(job["id"])


s = run("scan")
check("11~20위로 분류", s["status"] == "done" and s["result"]["items"][0]["state"] == "near")
check("실제 걸린 글로 바꿔 보여준다", s["result"]["items"][0]["post_url"].endswith("/me/777"))
c1 = run("compare", "제주도렌터카")
check("직전 순위는 찾기 결과에서", c1["result"]["previous"]["rank"] == 14 and c1["result"]["previous"]["edited"] is None)
check("내 글은 상위 글에 넣지 않는다", all("/me/" not in t["url"] for t in c1["result"]["tops"]))
state.update(rank=8, text="고친 글")
c2 = run("compare", "제주도렌터카")
check("고친 뒤 14위 → 8위", (c2["result"]["previous"]["rank"], c2["result"]["rank"], c2["result"]["previous"]["edited"])
      == (14, 8, True))
state["rank"] = None
c3 = run("compare", "제주도렌터카")
check("순위 밖이면 직전에 본 글과 비교", c3["status"] == "done" and c3["result"]["state"] == "out"
      and c3["result"]["mine"]["url"].endswith("/777"))
c4 = run("compare", "전혀다른말")
check("쓴 글이 없으면 이유를 말한다", c4["status"] == "failed" and "찾지 못했습니다" in c4["error"])
state["ok"] = False
s2 = run("scan")
check("검색결과를 못 읽으면 '없음'이 아니라 실패", s2["status"] == "failed" and "읽지 못했습니다" in s2["error"])

print("플랜")
for f in ("near_page_keywords", "near_page_scan_daily", "near_page_compare_daily"):
    v = [PLAN_LIMITS[p][f] for p in PLAN_LIMITS]
    check(f"{f} {v}", all(x > 0 for x in v) and v == sorted(v))

print("\n실패:", ", ".join(failures) or "없음")
sys.exit(bool(failures))
