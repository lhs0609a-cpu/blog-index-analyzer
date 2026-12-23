# -*- coding: utf-8 -*-
"""
순위 알림 테스트 — 이력이 이어지는가, 거짓 하락을 알리지 않는가, 실제로 전달되는가.

실행: python flyio-backend/tests/test_rank_alert.py
"""
import asyncio
import os
import sys
import tempfile
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
TMP = tempfile.mkdtemp()

from database.rank_tracker_db import RankTrackerDB  # noqa: E402
from database.notification_db import NotificationDB  # noqa: E402
from services.keyword_extractor import KeywordExtractor  # noqa: E402
from services.rank_drop import detect_rank_drops  # noqa: E402
import database.notification_db as ndb_mod  # noqa: E402
import database.user_db as user_mod  # noqa: E402
import routers.rank_tracker as rt  # noqa: E402
import services.plan_limits as plans  # noqa: E402
import services.rank_checker as rc  # noqa: E402
import services.user_alerts as alerts  # noqa: E402

failures = []


def check(name, cond, detail=''):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f'  — {detail}' if detail else ''))
    if not cond:
        failures.append(name)


def rows(ranks, step=1):
    base = datetime(2026, 12, 1)
    return [{"keyword_id": 1, "keyword": "강남맛집", "post_title": "t", "post_url": "u",
             "day": (base + timedelta(days=i * step)).strftime("%Y-%m-%d"), "rank": r}
            for i, r in enumerate(ranks)]


print("하락 규칙")
check("이틀 연속 10위 밖 → 알림", len(detect_rank_drops(rows([3, None, None]))) == 1)
check("하루만 빠짐 → 알리지 않음", not detect_rank_drops(rows([3, 3, None])))
check("빠졌다 돌아옴 → 알리지 않음", not detect_rank_drops(rows([3, None, 3])))
check("같은 하락은 다음 날 다시 안 걸림", not detect_rank_drops(rows([3, None, None, None])))
check("1칸 흔들림 → 알리지 않음", not detect_rank_drops(rows([3, 4, 4])))
check("3칸 이상 이틀 연속 → 알림", len(detect_rank_drops(rows([2, 6, 5]))) == 1)
check("원래 10위 밖 → 알리지 않음", not detect_rank_drops(rows([None, None, None])))
check("측정 간격이 벌어지면 비교 안 함", not detect_rank_drops(rows([3, None, None], step=7)))
check("측정 이틀치뿐 → 알리지 않음", not detect_rank_drops(rows([3, None])))

print("키워드 추출")
ex = KeywordExtractor()
check("띄어쓴 제목에서 조합 키워드", ex.extract("강남 맛집 추천 베스트 5") == ["강남맛집"], str(ex.extract("강남 맛집 추천 베스트 5")))
check("첫 세그먼트가 중지단어면 다음으로", bool(ex.extract("드디어! 제주 렌트카 예약")), str(ex.extract("드디어! 제주 렌트카 예약")))

print("전체 흐름 (측정 → 이력 → 알림)")
db = RankTrackerDB(os.path.join(TMP, "rank.db"))
ndb = NotificationDB(os.path.join(TMP, "noti.db"))
rt.get_rank_tracker_db = lambda: db
ndb_mod.get_notification_db = alerts.get_notification_db = lambda: ndb


class FakeUsers:
    def get_user_by_id(self, uid):
        return {"id": uid, "email": "someone@example.com", "is_active": 1, "is_admin": 0}


user_mod.get_user_db = lambda: FakeUsers()
mails = []
alerts.send_mail = lambda to, subject, text, html=None: mails.append((to, subject, text, html)) or True
plan = {"rank_alert": True}
plans.limits_for_user = lambda uid: plan

state = {"rank": 2, "ok": True}


async def fake_measure(self, keyword, blog_id, max_results=10):
    return state["ok"], state["rank"] if state["ok"] else None


async def fake_view(self, *a, **k):
    return None


rc.RankChecker.measure_blog_tab_rank = fake_measure
rc.RankChecker.check_view_tab_rank = fake_view
_sleep = asyncio.sleep
rt.asyncio.sleep = lambda *_: _sleep(0)


async def fake_posts(blog_id):
    return [{"link": "https://blog.naver.com/me/223000000001?fromRss=true", "title": "강남 맛집 추천",
             "pubDate": None}]


import routers.content_lifespan as cl  # noqa: E402
cl.fetch_blog_posts_via_rss = fake_posts

blog = db.add_tracked_blog(7, "me", "내 블로그")
bid = blog["id"]


def run_day(days_ago):
    """하루치 측정을 돌리고 그 이력을 days_ago 일 전으로 옮긴다."""
    tid = f"t{days_ago}-{len(mails)}-{os.urandom(3).hex()}"
    db.create_check_task(tid, 7, bid)
    with db.get_connection() as c:
        mx = c.execute("SELECT COALESCE(MAX(id),0) FROM rank_history").fetchone()[0]
    real = rt._send_rank_drop_alert
    sent = []

    async def deferred(d, b, x):
        with d.get_connection() as c:
            c.execute("UPDATE rank_history SET checked_at = DATETIME(checked_at, ?) WHERE id > ?",
                      (f"-{days_ago} days", mx))
        await real(d, b, x)
        sent.append(1)
    rt._send_rank_drop_alert = deferred
    asyncio.run(rt.run_rank_check(tid, bid, "me", 50, True))
    rt._send_rank_drop_alert = real


run_day(3)
ids1 = [k["id"] for k in db.get_post_keywords(1)]
db.add_post_keyword(1, "직접추가", priority=9, is_manual=True)
state["ok"] = False
run_day(2)
with db.get_connection() as c:
    n = c.execute("SELECT COUNT(*) FROM rank_history").fetchone()[0]
check("측정 실패는 이력에 안 남음", n == len(ids1), f"{n}행")
state.update(ok=True, rank=None)
run_day(1)
check("하루짜리 이탈로는 조용함", not mails)
run_day(0)
kws = db.get_post_keywords(1)
check("매일 측정해도 키워드 id 유지", [k["id"] for k in kws if not k["is_manual"]] == ids1)
check("직접 추가한 키워드가 살아 있음", any(k["keyword"] == "직접추가" for k in kws))
check("이틀째에 메일 1통", len(mails) == 1, mails[0][1] if mails else "")
inbox = ndb.get_user_notifications("7")
check("알림창에도 1건", len(inbox) == 1 and "10위 밖" in inbox[0]["message"], inbox[0]["message"] if inbox else "")
run_day(0)
check("같은 날 다시 재도 중복 없음", len(mails) == 1)

print("설정·플랜·소유권")
alerts.send_mail = lambda *a, **k: mails.append("x") or True
ndb.update_user_settings("7", {"email_enabled": 0})
r = alerts.send_alert(7, kind="t", title="<b>", intro="i", lines=["l"], path="/x")
check("메일을 끄면 안 보냄", r == {"in_app": True, "email": False}, str(r))
_, body = alerts._render("<b>제목", "i", ["<script>"], "https://x", "")
check("메일 본문 이스케이프", "<script>" not in body)
nid = inbox[0]["id"]
check("남의 알림은 못 지움", not ndb.delete_notification(nid, "8") and ndb.delete_notification(nid, "7"))

print()
print("실패:", failures if failures else "없음")
sys.exit(1 if failures else 0)
