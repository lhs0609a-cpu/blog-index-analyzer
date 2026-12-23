"""
내가 이길 수 있는 키워드 추천 — 후보를 고르는 부분.

이길 수 있는지는 여기서 말하지 않는다. 후보만 고르고, 판정은 이미 실제 검색결과로
채점하는 keyword_verdict 큐가 한다. 검색량·유사도만으로 "가능"이라고 하면
기존 '1위 보장' 화면들의 잘못을 되풀이하게 된다.
"""
import math
from collections import Counter
from typing import Dict, List

from services.exposure_ceiling import _STOP_BIGRAMS, _char_bigrams, _fetch_volumes

MIN_VOLUME = 100        # 이보다 작으면 이겨도 유입이 거의 없다
MAX_VOLUME = 30_000     # 이보다 크면 판정에 몇 분을 써도 거의 다 '어려움'이다
SEED_POSTS = 20


def pick_candidates(titles: List[str], volumes: Dict[str, int], count: int) -> List[Dict]:
    """[{keyword, volume}] — 내가 이미 여러 번 쓴 주제이면서 수요가 있는 순."""
    topic: Counter = Counter()
    for t in titles:
        topic.update(_char_bigrams(t) - _STOP_BIGRAMS)

    scored = []
    for kw, volume in volumes.items():
        if not MIN_VOLUME <= volume <= MAX_VOLUME:
            continue
        grams = _char_bigrams(kw) - _STOP_BIGRAMS
        if not grams:
            continue
        # 키워드의 절반 이상이 내 글 제목에 나온 말이어야 '내 주제'다
        known = [g for g in grams if topic[g]]
        if len(known) * 2 < len(grams):
            continue
        fit = sum(min(topic[g], 5) for g in known) / len(grams)
        # 검색량은 로그로만 반영하고 5천이 넘으면 깎는다 — 큰 키워드가 후보를 독식하지 않게
        demand = math.log10(volume) - (max(0.0, math.log10(volume / 5000)) * 2)
        scored.append((fit * demand, kw, volume, _char_bigrams(kw)))

    picked: List[tuple] = []
    for item in sorted(scored, key=lambda x: (-x[0], x[1])):
        # '강남맛집'·'강남맛집추천' 처럼 사실상 같은 키워드에 판정을 두 번 쓰지 않는다
        if all(len(item[3] & p[3]) / len(item[3] | p[3]) < 0.6 for p in picked):
            picked.append(item)
        if len(picked) >= count:
            break
    return [{"keyword": kw, "volume": v} for _, kw, v, _ in picked]


async def fetch_candidates(posts: List[Dict], count: int) -> List[Dict]:
    """검색량을 못 가져오면 RuntimeError — '추천할 키워드 없음'과 섞지 않는다."""
    from services.keyword_extractor import KeywordExtractor
    ex = KeywordExtractor()
    titles = [p.get("title") or "" for p in posts]
    seeds = list(dict.fromkeys(kw for t in titles[:SEED_POSTS] for kw in ex.extract(t)))
    if not seeds:
        return []
    volumes = await _fetch_volumes(seeds[:30])
    if not volumes:
        raise RuntimeError("volume_unavailable")
    return pick_candidates(titles, volumes, count)
