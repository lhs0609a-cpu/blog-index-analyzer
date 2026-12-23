"""
순위 하락 감지 — "키워드가 밀리면 알려 줍니다" 를 지키는 규칙.

**이틀 연속 확인된 하락만 알린다.** 검색 순위는 하루 단위로 출렁이고(단일 시점은
noisy — B 검증 n=436), 하루짜리 흔들림을 매번 알리면 사용자가 알림을 꺼 버린다.
기준일이 매일 한 칸씩 밀리므로 같은 하락은 한 번만 걸린다.
"""
from datetime import date
from itertools import groupby
from typing import Dict, List

TOP_N = 10            # 측정 범위가 상위 10위까지다. 없으면 '10위 밖'.
MIN_DROP = 3          # 10위 안에서의 하락은 이만큼 이상일 때만
MAX_SPAN_DAYS = 5     # 세 측정이 이보다 벌어져 있으면 비교하지 않는다


def detect_rank_drops(daily: List[Dict]) -> List[Dict]:
    """daily: get_daily_ranks() 결과 (keyword_id, day 오름차순). rank=None 은 10위 밖."""
    drops = []
    for _, group in groupby(daily, key=lambda r: r["keyword_id"]):
        rows = list(group)[-3:]
        if len(rows) < 3:
            continue
        base, d1, d2 = rows
        if (date.fromisoformat(d2["day"]) - date.fromisoformat(base["day"])).days > MAX_SPAN_DAYS:
            continue
        if base["rank"] is None:
            continue
        r1 = d1["rank"] if d1["rank"] is not None else TOP_N + 1
        r2 = d2["rank"] if d2["rank"] is not None else TOP_N + 1
        out = r1 > TOP_N and r2 > TOP_N
        if not out and min(r1, r2) - base["rank"] < MIN_DROP:
            continue
        drops.append({
            "keyword_id": d2["keyword_id"], "keyword": d2["keyword"],
            "post_title": d2["post_title"], "post_url": d2["post_url"],
            "from_rank": base["rank"], "to_rank": d2["rank"],
        })
    # 많이 잃은 것부터: 원래 순위가 높았던 키워드가 먼저
    return sorted(drops, key=lambda x: (x["to_rank"] is not None, x["from_rank"]))


def describe(drop: Dict) -> str:
    to = f"{drop['to_rank']}위" if drop["to_rank"] else f"{TOP_N}위 밖"
    return f"'{drop['keyword']}' {drop['from_rank']}위 → {to}"
