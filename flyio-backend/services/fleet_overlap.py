"""
여러 블로그를 굴리는 사람의 자기잠식 진단.

왜 이것인가 (2026-12-01):
블스피 매출 전부가 블로그 3개 이상 운영자에게서 나왔다(1개 운영자 88명 중 결제 0,
3개 이상 6명 중 2명). 그 두 고객(골프 회원권 중개·청소업)은 같은 업종 키워드를
블로그 여러 개에 뿌리고 있었고, RSS 로 재 보니 결제 고객 한 명의 10개 블로그
사이에 제목이 사실상 같은 글이 769쌍이었다. 같은 검색어로 자기 블로그끼리 싸우거나
유사문서로 묶여 둘 다 누락되는 자리다. 이걸 보여 주는 곳은 시장에 없다.

판정은 두 가지다.
- 쌍둥이 글: 서로 다른 블로그의 두 제목이 토큰 자카드 0.45+ 이면서
  (자카드, 문자열 유사도) 중 큰 값이 0.6+. 지역어만 바꾼 쌍("고덕 후드청소…" vs
  "강동구 후드청소…")이 잡히는 문턱이다.
- 겹치는 키워드: 두 블로그 이상이 제목에 같은 단어를 쓴다.

RSS 는 블로그당 최근 50개까지만 준다 — 그래서 '최근 글 기준' 진단이다.
"""
import asyncio
import html
import re
import time
from difflib import SequenceMatcher
from itertools import combinations
from typing import Dict, List, Optional

import httpx

MAX_BLOGS = 30
POSTS_PER_BLOG = 50
CACHE_TTL = 6 * 3600

_JOSA = ('으로', '에서', '에게', '까지', '부터', '이랑', '하고', '처럼', '보다',
         '은', '는', '이', '가', '을', '를', '의', '에', '로', '와', '과', '도', '만')
_STOP = {
    '후기', '방법', '추천', '정리', '이유', '가지', '오늘', '진짜', '그리고', '있는', '하는',
    '위한', '대한', '함께', '소개', '안내', '정보', '이야기', '일상', '리뷰', '포스팅', '블로그',
    '최신', '완벽', '완벽하게', '총정리', '꿀팁', '비교', '가격', '비용', '어디', '어떻게', '무엇',
    '현장', '진행', '작업', '서비스', '전문', '전문업체', '업체', '관리', '이용', '조건', '차이',
    '혜택', '가능', '꼼꼼하게', '깔끔하게', '확인', '필요', '선택', '기준', '체크', '포인트',
    '주의', '장점', '단점', '특징', '종류', '까지', '모든', '가장', '제대로',
}


def tokens(title: str) -> List[str]:
    out = []
    for w in re.findall(r'[가-힣A-Za-z0-9]{2,}', title):
        if w.isdigit():
            continue
        if re.fullmatch(r'[가-힣]{3,}', w):
            for j in _JOSA:
                if w.endswith(j) and len(w) - len(j) >= 2:
                    w = w[: -len(j)]
                    break
        w = w.lower()
        if w in _STOP or len(w) < 2:
            continue
        out.append(w)
    return out


def parse_rss(xml: str) -> List[Dict]:
    items = []
    for m in re.finditer(r'<item>(.*?)</item>', xml, re.S):
        it = m.group(1)
        t = re.search(r'<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>', it, re.S)
        l = re.search(r'<link>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</link>', it, re.S)
        d = re.search(r'<pubDate>(.*?)</pubDate>', it, re.S)
        if t:
            items.append({
                'title': html.unescape(t.group(1).strip()),
                'link': (l.group(1).strip() if l else ''),
                'date': (d.group(1).strip() if d else ''),
            })
    return items


async def fetch_posts(blog_ids: List[str], limit: int = POSTS_PER_BLOG) -> Dict[str, Optional[List[Dict]]]:
    sem = asyncio.Semaphore(6)
    async with httpx.AsyncClient(timeout=10, headers={'User-Agent': 'Mozilla/5.0'}) as c:
        async def one(b):
            async with sem:
                try:
                    r = await c.get(f'https://rss.blog.naver.com/{b}.xml')
                    if r.status_code != 200:
                        return b, None
                    return b, parse_rss(r.text)[:limit]
                except Exception:
                    return b, None
        return dict(await asyncio.gather(*[one(b) for b in blog_ids]))


def analyze(posts_by_blog: Dict[str, Optional[List[Dict]]]) -> Dict:
    blogs = {b: p for b, p in posts_by_blog.items() if p}
    flat = []
    for b, ps in blogs.items():
        for p in ps:
            tk = tokens(p['title'])
            if len(tk) >= 2:
                flat.append((b, p, set(tk), re.sub(r'[^가-힣a-z0-9]', '', p['title'].lower())))
    twins = []
    for (b1, p1, s1, n1), (b2, p2, s2, n2) in combinations(flat, 2):
        if b1 == b2:
            continue
        inter = len(s1 & s2)
        if inter < 2:
            continue
        jac = inter / len(s1 | s2)
        if jac < 0.45:
            continue
        score = max(jac, SequenceMatcher(None, n1, n2).ratio())
        if score >= 0.6:
            twins.append({
                'score': round(score, 2),
                'shared': sorted(s1 & s2),
                'a': {'blog': b1, **p1},
                'b': {'blog': b2, **p2},
            })
    twins.sort(key=lambda x: -x['score'])

    kw: Dict[str, Dict[str, int]] = {}
    for b, ps in blogs.items():
        for p in ps:
            for t in set(tokens(p['title'])):
                kw.setdefault(t, {}).setdefault(b, 0)
                kw[t][b] += 1
    shared = [
        {'keyword': k, 'blogs': len(v), 'posts': sum(v.values()), 'by_blog': v}
        for k, v in kw.items() if len(v) >= 2
    ]
    shared.sort(key=lambda x: (-x['blogs'], -x['posts']))

    pair_counts: Dict[str, int] = {}
    for t in twins:
        key = ' ↔ '.join(sorted([t['a']['blog'], t['b']['blog']]))
        pair_counts[key] = pair_counts.get(key, 0) + 1
    worst_pairs = sorted(
        [{'pair': k, 'twins': v} for k, v in pair_counts.items()], key=lambda x: -x['twins']
    )

    return {
        'blogs_checked': len(blogs),
        'blogs_failed': [b for b, p in posts_by_blog.items() if not p],
        'posts_checked': sum(len(p) for p in blogs.values()),
        'twins': twins,
        'shared_keywords': shared,
        'worst_pairs': worst_pairs,
    }


_cache: Dict[int, tuple] = {}
_locks: Dict[int, asyncio.Lock] = {}


async def overlap_for(user_id: int, blog_ids: List[str], refresh: bool = False) -> Dict:
    """사용자별 6시간 캐시. 같은 사람이 연달아 눌러도 RSS 를 한 번만 긁는다."""
    key = tuple(sorted(blog_ids))[:MAX_BLOGS]
    hit = _cache.get(user_id)
    if hit and not refresh and hit[1] == key and time.time() - hit[0] < CACHE_TTL:
        return hit[2]
    lock = _locks.setdefault(user_id, asyncio.Lock())
    async with lock:
        hit = _cache.get(user_id)
        if hit and not refresh and hit[1] == key and time.time() - hit[0] < CACHE_TTL:
            return hit[2]
        posts = await fetch_posts(list(key))
        res = await asyncio.to_thread(analyze, posts)
        res['generated_at'] = int(time.time())
        _cache[user_id] = (time.time(), key, res)
        return res
