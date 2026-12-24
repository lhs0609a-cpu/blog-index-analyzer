"""
상위 글과 내 글의 차이 비교 — 글을 읽고(fetch_post) 비교하는(compare) 부분.

원칙:
- 차이는 **관측값**이고 원인이 아니다. "이걸 고치면 몇 위"라고 말하지 않는다.
- 기준은 평균이 아니라 중앙값이다. 사진 90장짜리 글 하나가 평균을 끌어올린다.
- 상위 글도 절반 이상이 하는 것만 권한다. 한두 개만 하는 건 그 글의 개성이다.
- 못 읽은 글은 0자가 아니라 '비교에서 제외'다.
- 넘치는 항목(내 글이 더 길다 등)은 지적하지 않는다.
"""
import asyncio
import logging
import re
import statistics
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

KST = timezone(timedelta(hours=9))
MIN_TOPS = 3            # 이보다 적으면 '상위 글의 공통점'이라고 부를 수 없다
INTRO_CHARS = 200
SHORT_RATIO = 0.7       # 중앙값의 70% 미만일 때만 부족하다고 말한다
STALE_DAYS = 180
MAX_TOPICS = 6
_ZERO_WIDTH = chr(0x200b)   # 스마트에디터가 빈 줄에 넣는 글자

_POST = re.compile(r"blog\.naver\.com/([^/?#]+)/(\d+)")
_UA_M = ("Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")
_UA_PC = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")


def squash(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


# ── 글 읽기 ───────────────────────────────────────────────────────

def _age_days(raw: str, now: datetime) -> Optional[int]:
    m = re.search(r"(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})", raw or "")
    if m:
        try:
            return max(0, (now.date() - datetime(*map(int, m.groups())).date()).days)
        except ValueError:
            return None
    return 0 if re.search(r"방금|분 전|시간 전", raw or "") else None


def parse_post(html: str, now: Optional[datetime] = None) -> Optional[Dict]:
    """모바일·PC 글 HTML → 비교에 쓰는 값. 본문을 못 찾으면 None."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    body = soup.select_one(".se-main-container")
    legacy = body is None       # 구 에디터 글은 구조가 없어 소제목을 셀 수 없다
    body = body or soup.select_one("#postViewArea, .post_ct, ._postView")
    if body is None:
        return None
    title_el = soup.select_one(".se-title-text, .tit_h3")
    og = soup.select_one('meta[property="og:title"]')
    title = title_el.get_text(" ", strip=True) if title_el else (og.get("content") or "" if og else "")
    date_el = soup.select_one(".blog_date, .se_publishDate, .se-publishDate")

    images = len(body.select(".se-image-resource")) or (len(body.select("img")) if legacy else 0)
    videos = len(body.select(".se-video"))
    maps = len(body.select(".se-placesMap, .se-map"))
    tables = len(body.select(".se-table"))
    # 한국 블로그는 소제목 자리에 인용구를 많이 쓴다. 긴 인용은 소제목이 아니다.
    headings = []
    for el in body.select(".se-sectionTitle, .se-quotation"):
        text = el.get_text(" ", strip=True)
        if 2 <= len(text) <= 40:
            headings.append(text)

    # 지도 주소·링크 미리보기·버튼 글자는 글쓴이가 쓴 본문이 아니다
    for el in body.select(".se-placesMap, .se-map, .se-oglink, .se-blind, .se-sticker, script, style, button"):
        el.decompose()
    text = body.get_text("\n", strip=True).replace(_ZERO_WIDTH, "")
    if len(squash(text)) < 30 and not images:
        return None
    return {
        "title": title, "text": text, "headings": headings,
        "length": len(squash(text)), "images": images, "videos": videos,
        "maps": maps, "tables": tables,
        "heading_count": None if legacy else len(headings),
        "age_days": _age_days(date_el.get_text(strip=True) if date_el else "",
                              now or datetime.now(KST)),
    }


async def fetch_post(client, url: str) -> Optional[Dict]:
    """모바일을 먼저, 안 되면 PC. 둘은 막히는 시점이 다르다(routers/blogs 의 실측 기록)."""
    m = _POST.search(url or "")
    if not m:
        return None
    blog_id, no = m.groups()
    for target, ua in (
        (f"https://m.blog.naver.com/{blog_id}/{no}", _UA_M),
        (f"https://blog.naver.com/PostView.naver?blogId={blog_id}&logNo={no}&redirect=Dlog", _UA_PC),
    ):
        try:
            r = await client.get(target, timeout=10, headers={
                "User-Agent": ua, "Accept-Language": "ko-KR,ko;q=0.9",
                "Referer": "https://search.naver.com/"})
            if r.status_code == 200:
                post = await asyncio.to_thread(parse_post, r.text)
                if post:
                    return {**post, "url": f"https://blog.naver.com/{blog_id}/{no}"}
        except Exception as e:
            logger.info(f"[compare] 글 읽기 실패 {target}: {type(e).__name__}")
    return None


# ── 상위 글이 공통으로 다루는 말 ─────────────────────────────────

_JOSA = sorted(("은 는 이 가 을 를 의 에 도 로 과 와 만 에서 으로 까지 부터 에는 에도 이나 나 하고 이랑 랑 "
                "처럼 보다 마다 에게 이라 라 이고 이며 이라고 라고 이라는 라는 으로는 에서는 에서도").split(),
               key=len, reverse=True)
# 격조사 → 앞말에 받침이 있어야 하는가 (None 은 무관)
_CASE = {"을": True, "를": False, "은": True, "는": False, "이": True, "가": False,
         "과": True, "와": False, "의": None, "에": None, "도": None, "에서": None, "만": None}
# 서술어 꼴. 명사만 남겨야 '다루지 않은 주제'라고 부를 수 있다.
_VERBAL = re.compile(
    r"(니다|어요|아요|예요|에요|네요|세요|해요|돼요|워요|려요|나요|까요|거든요|더라구요|더라고요|군요|죠|지만|는데|은데|한데|던데|"
    r"어서|아서|해서|워서|려서|면서|하고|하는|하며|하면|하게|하기|하여|해도|해야|했던|했고|했다|하다|한다|된다|되는|되어|되고|"
    r"있는|있어|있고|있다|있게|있을|없는|없이|없고|없어|같은|같이|같아|좋은|좋아|좋고|좋게|많은|많이|많아|라서|이라|으면|려면|려고|"
    r"었고|았고|었는|았는|었던|았던|는지|은지|을지|할지|인지|는게|은게|던지|든지|답게|롭게|스럽게|스러운|적인|적으로|"
    r"[가-힣]한|[가-힣]할|[가-힣]된|[가-힣]될|[가-힣]던|[가-힣]며|[가-힣]는|[가-힣]은|[가-힣]을|[가-힣]를)$")
_STOP = set((
    "오늘 이번 정말 진짜 너무 아주 매우 조금 약간 바로 역시 물론 특히 그리고 그런데 하지만 그래서 또한 또는 혹은 및 "
    "저는 제가 저희 우리 여기 거기 저기 이곳 그곳 이것 그것 때문 정도 경우 부분 생각 느낌 사람 사람들 분들 모두 다른 "
    "모든 어떤 이런 그런 저런 직접 함께 따로 가장 제일 먼저 다시 계속 이미 아직 항상 완전 엄청 살짝 그냥 "
    "포스팅 블로그 이웃 공감 댓글 사진 후기 리뷰 추천 방문 소개 정보 정리 내용 확인 이용 사용 참고 안녕하세요 감사합니다 "
    "하나 둘 두번 한번 번째 개인적 개인 하루 요즘 최근 지금 이후 이전 다음 처음 마지막 중간 종류 자체 자리 "
    "관련 대한 대해 통해 위해 따라 따른 위한 모습 시작 가능 필요 준비 선택 기준 방법 이유 "
    "네이버 협찬 제공 작성 원고료 업체 소정 수수료 "
    # 어느 주제에나 나와서 '빠진 내용'이 되지 못하는 명사
    "이상 이하 순서 안내 실제 대상 내부 외부 단계 결과 상태 상황 문제 부분들 의미 도움 관리 진행 변화 차이 "
    "특징 장점 단점 중요 평소 일상 시간 날짜 하나씩 여러 각각 전체 일부 대부분 기본 추가 별도 "
    "본인 자신 주변 위치 근처 앞쪽 뒤쪽 안쪽 위쪽 아래 마음 기분 기억 순간 이야기 질문 궁금 "
    "글쓴이 작성자 출처 링크 클릭 버튼 화면 이미지 영상 제목 본문 목차 "
    "분위기 느낌들 최고 만족 원하 나름 무엇 누구 언제 어디 얼마 그때 이때 당일 매일 매번 "
    "메뉴 개월 가지 이름 며칠 몇몇 "
    "편이 건물 한쪽 양쪽 쪽으로 다양 간단 자세 설명 해당 "
    "있습니다 없습니다 합니다 입니다 http https www com naver blog").split())


def _tokens(text: str) -> List[str]:
    return re.findall(r"[가-힣]{2,}|[A-Za-z]{3,}", text or "")


def _roots(token_counts: Counter) -> Dict[str, str]:
    """토큰 → 조사를 뗀 꼴. 뗀 꼴이 말뭉치에 홀로 나올 때만 뗀다('어린이'→'어린' 방지)."""
    out = {}
    for t in token_counts:
        root = t
        for j in _JOSA:
            if t.endswith(j) and len(t) - len(j) >= 2 and token_counts[t[:-len(j)]]:
                root = t[:-len(j)]
                break
        out[t] = root
    return out


def _nouns(token_counts: Counter) -> set:
    """명사로 볼 수 있는 말. 형태소 분석기 없이, 격조사가 서로 다르게 두 가지 이상 붙었는지로 가린다.

    '보면'·'들어'·'매일'에는 을/를·이/가가 붙지 않는다. 받침이 맞는 조사만 센다.
    """
    seen: Dict[str, set] = {}
    for t in token_counts:
        for j, final in _CASE.items():
            stem = t[:-len(j)]
            if not t.endswith(j) or len(stem) < 2 or not "가" <= stem[-1] <= "힣":
                continue
            jong = (ord(stem[-1]) - 0xAC00) % 28
            if final is None or final == bool(jong):
                seen.setdefault(stem, set()).add(j)
    return {s for s, js in seen.items() if len(js) >= 2 and token_counts[s]}


def missing_topics(mine: Dict, tops: List[Dict], keyword: str) -> List[Dict]:
    """상위 글 절반 이상(최소 3개)이 다루는데 내 글에는 한 번도 없는 말."""
    docs = [Counter(_tokens(t["title"] + "\n" + t["text"])) for t in tops]
    corpus: Counter = Counter()
    for d in docs:
        corpus.update(d)
    roots, nouns = _roots(corpus), _nouns(corpus)
    kw, my_text = squash(keyword), squash(mine["title"] + mine["text"])
    need = max(MIN_TOPS, -(-len(tops) // 2))

    rooted = []
    for d in docs:
        c: Counter = Counter()
        for tok, n in d.items():
            c[roots[tok]] += n
        rooted.append(c)
    found = []
    for term in {t for c in rooted for t in c}:
        low = term.lower()
        if (term in _STOP or low in _STOP or low in kw or low in my_text
                or not (term.isascii() or (term in nouns and not _VERBAL.search(term)))):
            continue
        if term.endswith("에"):       # '2층에' 의 '층에'
            continue
        used = [i for i, c in enumerate(rooted) if c[term]]
        if len(used) < need:
            continue
        in_heading = sum(any(low in squash(h) for h in tops[i]["headings"]) for i in used)
        repeat = statistics.median(rooted[i][term] for i in used)
        found.append((len(used) + in_heading + min(repeat, 4) / 2, term, used))

    out: List[Dict] = []
    for _, term, used in sorted(found, key=lambda x: (-x[0], x[1])):
        # '주차'와 '주차장'은 한 번만
        if any(term in o["term"] or o["term"] in term for o in out):
            continue
        out.append({"term": term, "used": len(used), "example": _example(term, [tops[i] for i in used])})
        if len(out) >= MAX_TOPICS:
            break
    return out


def _example(term: str, posts: List[Dict]) -> Optional[Dict]:
    """그 말이 실제로 어떻게 쓰였는지 한 줄. 소제목을 먼저 찾는다."""
    for p in posts:
        for h in p["headings"]:
            if term in h:
                return {"text": h, "url": p["url"]}
    for p in posts:
        for line in p["text"].split("\n"):
            if term in line and 8 <= len(line) <= 80:
                return {"text": line, "url": p["url"]}
    return None


# ── 비교 ──────────────────────────────────────────────────────────

def _median(values: List) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return statistics.median(vals) if len(vals) >= MIN_TOPS else None


def compare(mine: Dict, tops: List[Dict], keyword: str) -> Dict:
    """{metrics, topics, actions}. tops 는 MIN_TOPS 개 이상이어야 한다."""
    from services.keyword_verdict import _title_mentions

    n, kw = len(tops), squash(keyword)
    metrics = []
    for field, label, unit in (("length", "본문 글자 수", "자"), ("images", "사진", "장"),
                               ("heading_count", "소제목", "개"), ("videos", "동영상", "개"),
                               ("maps", "지도", "개"), ("tables", "표", "개"),
                               ("age_days", "발행 후 지난 날", "일")):
        vals = [t[field] for t in tops if t[field] is not None]
        med = _median(vals)
        if med is None or mine[field] is None:
            continue
        if field in ("videos", "maps", "tables") and not med and not mine[field]:
            continue
        metrics.append({"field": field, "label": label, "unit": unit, "mine": mine[field],
                        "median": round(med), "min": min(vals), "max": max(vals)})
    by = {m["field"]: m for m in metrics}
    actions: List[Dict] = []

    def act(field: str, title: str, why: str, how: str) -> None:
        actions.append({"field": field, "title": title, "why": why, "how": how})

    in_title = sum(_title_mentions(t["title"], keyword) for t in tops)
    if not _title_mentions(mine["title"], keyword) and in_title * 2 >= n:
        act("title", f"제목에 '{keyword}'를 넣으세요",
            f"상위 글 {n}개 중 {in_title}개는 제목에 이 말이 모두 들어 있고, 내 제목에는 빠진 말이 있습니다.",
            f"지금 제목 「{mine['title']}」의 앞쪽에 '{keyword}'를 자연스럽게 넣어 보세요.")

    topics = missing_topics(mine, tops, keyword)
    if topics:
        names = ", ".join(f"'{t['term']}'" for t in topics[:4])
        act("topics", "빠진 내용을 채우세요",
            f"상위 글의 절반 이상이 쓰는 말 중 {names} 등 {len(topics)}개가 내 글에는 없습니다."
            if len(topics) > 1 else f"상위 글의 절반 이상이 쓰는 {names}가 내 글에는 없습니다.",
            "이 중 내 글을 찾는 사람에게 실제로 필요한 것만 골라, 직접 아는 내용으로 한 문단씩 더하세요. 단어만 끼워 넣지는 마세요.")

    intro = lambda p: _title_mentions(squash(p["text"])[:INTRO_CHARS], keyword)  # noqa: E731
    top_intro = sum(map(intro, tops))
    if not intro(mine) and top_intro * 2 >= n:
        act("intro", f"첫 문단에서 '{keyword}'를 바로 언급하세요",
            f"상위 글 {n}개 중 {top_intro}개가 첫 {INTRO_CHARS}자 안에 이 키워드를 씁니다.",
            "인사말을 줄이고, 이 글이 무엇을 알려 주는지 첫 두세 문장에 쓰세요.")

    def short(field: str) -> Optional[Dict]:
        m = by.get(field)
        return m if m and m["median"] and m["mine"] < m["median"] * SHORT_RATIO else None

    if m := short("length"):
        act("length", f"본문을 {m['median'] - m['mine']:,}자쯤 더 채울 여지가 있습니다",
            f"상위 글의 가운데값은 {m['median']:,}자, 내 글은 {m['mine']:,}자입니다.",
            "같은 말을 늘리지 말고, 위에서 빠진 내용이나 읽는 사람이 이어서 물을 질문에 답하세요.")
    if (m := short("heading_count")) and m["median"] >= 2:
        act("heading_count", "소제목으로 나누세요",
            f"상위 글의 소제목은 보통 {m['median']}개, 내 글은 {m['mine']}개입니다.",
            "내용이 바뀌는 곳마다 소제목이나 인용구를 넣어 훑어보기 쉽게 하세요.")
    if (m := short("images")) and m["median"] - m["mine"] >= 2:
        act("images", f"사진을 {m['median'] - m['mine']}장쯤 더 넣어 보세요",
            f"상위 글의 사진은 보통 {m['median']}장, 내 글은 {m['mine']}장입니다.",
            "이미 찍어 둔 사진 중 본문 설명을 돕는 것을 고르세요. 다른 글에 쓴 사진은 피하세요.")
    maps_used = sum(1 for t in tops if t["maps"])
    if not mine["maps"] and maps_used * 2 > n:
        act("maps", "장소 지도를 넣으세요", f"상위 글 {n}개 중 {maps_used}개에 네이버 지도가 있습니다.",
            "글에 나오는 장소를 편집기의 '장소' 메뉴로 넣으세요.")
    if (m := by.get("age_days")) and m["mine"] > STALE_DAYS and m["median"] * 3 < m["mine"]:
        act("age_days", "바뀐 정보를 갱신하세요",
            f"내 글은 {m['mine']:,}일 전 글이고, 상위 글은 보통 {m['median']:,}일 됐습니다.",
            "가격·시간·절차처럼 달라졌을 내용을 확인해 고치세요. 많이 바뀌었다면 새 글로 쓰는 편이 나을 수 있습니다.")

    my_rate = squash(mine["text"]).count(kw) * 1000 / max(mine["length"], 1)
    top_rate = max(squash(t["text"]).count(kw) * 1000 / max(t["length"], 1) for t in tops)
    if my_rate > 5 and my_rate > top_rate * 1.5:
        act("repeat", f"'{keyword}' 반복을 줄이세요",
            f"내 글은 1,000자에 {my_rate:.0f}번 쓰고, 상위 글은 가장 많은 글도 {top_rate:.0f}번입니다.",
            "빼도 뜻이 통하는 곳에서는 지우세요.")
    return {"metrics": metrics, "topics": topics, "actions": actions}
