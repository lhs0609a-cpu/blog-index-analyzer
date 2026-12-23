# -*- coding: utf-8 -*-
"""
AI 인용 레이더·키워드 추천 테스트. 네트워크를 쓰지 않는다.

실행: python flyio-backend/tests/test_citation_radar.py
"""
import asyncio
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
os.environ["CITATION_RADAR_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "radar.db")

from database import citation_radar_db as db  # noqa: E402
from services import citation_radar as radar  # noqa: E402
from services.keyword_recommend import pick_candidates  # noqa: E402
import services.plan_limits as plans  # noqa: E402
import services.user_alerts as alerts  # noqa: E402

failures = []


def check(name, cond, detail=''):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f'  — {detail}' if detail else ''))
    if not cond:
        failures.append(name)


def hist(s):
    """C=인용 N=미인용 -=AI 답변 없음"""
    return [{"has_answer": c != "-", "cited": c == "C", "checked_at": "2026-12-01T00:00:00Z"} for c in s]


print("변화 판정")
for seq, want in [("CNN", "lost"), ("CN", None), ("CCN", None), ("CNNN", None), ("CNC", None),
                  ("C-N", None), ("C-N-N", "lost"), ("C---", None), ("NCC", "gained"), ("NNC", None),
                  ("CC", None), ("NN", None), ("", None)]:
    got = radar.detect_change(hist(seq))
    check(f"{seq or '(없음)'} → {want}", got == want, str(got))

print("확인 주기")
now = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)


def at(days):
    return db.iso(now - timedelta(days=days))


def due(checks, attempted=None, every=7):
    return radar.is_due({"attempted_at": attempted}, checks, every, now)


check("처음이면 바로", due([]))
check("주간: 3일째는 아직", not due([{**hist("C")[0], "checked_at": at(3)}]))
check("주간: 7일째 확인", due([{**hist("C")[0], "checked_at": at(7)}]))
check("뒤집히면 다음 날 재확인", due([{**hist("C")[0], "checked_at": at(8)}, {**hist("N")[0], "checked_at": at(1)}]))
check("방금 실패했으면 잠시 쉰다", not due([], attempted=db.iso(now - timedelta(hours=1))))

print("저장·한도·소유권")
db.init_citation_radar_db()
a = db.add_target(1, "me", "무릎통증", 2)
check("중복은 추가 안 됨", a and db.add_target(1, "me", "무릎통증", 2) is None)
b = db.add_target(1, "me", "허리통증", 2)
check("한도에서 멈춤", b and db.add_target(1, "me", "목통증", 2) is None)
check("남의 것은 못 지움", not db.remove_target(2, a))

print("한 바퀴 (빠짐 → 알림 한 통)")
state = {"mode": "C"}


async def fake_citation(keyword, blog_id=None):
    m = state["mode"]
    if m == "X":
        return {"ok": False, "error": "degraded_response"}
    src = [{"title": "t", "url": "u", "platform": "p", "blog_id": "me" if m == "C" else "other"}] if m != "-" else []
    return {"ok": True, "has_ai_answer": m != "-", "cited": m == "C", "sources": src, "blog_source_count": len(src)}


radar.ai_citation = fake_citation
radar.SPACING_S = 0
sent = []
alerts.send_alert = lambda uid, **k: sent.append((uid, k)) or {"in_app": True, "email": True}
plan = {"citation_radar_keywords": 10, "citation_radar_every_days": 1}
plans.limits_for_user = lambda uid: plan


def day(mode):
    state["mode"] = mode
    with db._conn() as c:   # 하루가 지난 것으로 만든다
        c.execute("UPDATE radar_checks SET checked_at = strftime('%Y-%m-%dT%H:%M:%SZ', checked_at, '-1 day')")
        c.execute("UPDATE radar_targets SET attempted_at = strftime('%Y-%m-%dT%H:%M:%SZ', attempted_at, '-1 day')")
    return asyncio.run(radar.tick())


day("C")
check("바로 다시 돌면 확인 안 함", asyncio.run(radar.tick())["checked"] == 0)
day("X")
check("측정 실패는 이력에 안 남음", len(db.get_checks(a)) == 1)
day("-")
day("N")
check("한 번 빠진 것으로는 조용함", not sent)
day("N")
check("두 번째에 묶어서 한 통", len(sent) == 1 and len(sent[0][1]["lines"]) == 2, sent[0][1]["title"] if sent else "")
day("N")
check("같은 변화는 다시 안 보냄", len(sent) == 1)
plan["citation_radar_keywords"] = 0
check("플랜이 끝나면 확인 멈춤", day("C")["checked"] == 0)

print("스캔 키워드")
kws = radar.keywords_from_posts([{"title": "무릎 통증 원인"}, {"title": "무릎 통증 원인"}, {"title": "제주 렌트카 예약 방법"}], 5)
check("중복 없이 글마다 하나", len(kws) == 2, str([k["keyword"] for k in kws]))

print("추천 후보")
titles = ["수원 캠핑장 가볼만한곳", "가평 캠핑장 후기", "캠핑 의자 고르는 법", "겨울 캠핑 준비물"]
vols = {"캠핑의자": 4000, "캠핑의자추천": 3900, "겨울캠핑준비물": 900, "캠핑": 200000, "자동차보험": 5000,
        "가평캠핑장": 8000, "수원캠핑장": 60, "캠핑장": 25000}
got = [c["keyword"] for c in pick_candidates(titles, vols, 5)]
check("내 주제만", "자동차보험" not in got, str(got))
check("너무 크거나 작은 검색량 제외", "캠핑" not in got and "수원캠핑장" not in got)
check("사실상 같은 키워드는 하나만", not {"캠핑의자", "캠핑의자추천"} <= set(got))
check("개수 상한", len(pick_candidates(titles, vols, 2)) == 2)

print()
print("실패:", failures if failures else "없음")
sys.exit(1 if failures else 0)
