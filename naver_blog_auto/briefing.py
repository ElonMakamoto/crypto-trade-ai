"""What Naver search already shows for a keyword: the topics the top blog posts in the results have in common.

The 2027 Naver editor rules (skills/naver-briefing-editor) want every item that AI 브리핑 and the cited blogs
cover (definition, criteria, cost, documents, steps, cautions, tips ...) answered under its own subtitle. The
app reads the blog posts listed on the Naver search pages (blog tab + main search) and counts which of those
items they mention. Empty when Naver can't be reached: the writer then picks the items itself.
"""
import html
import re
from collections import OrderedDict

import keywords

# (label shown to the AI, words that mean the item is covered)
FACETS = [
    ("뜻·정의", r"뜻|정의|이란|란\?|무엇|개념"),
    ("기준·조건·대상", r"기준|조건|자격|대상"),
    ("비용·가격", r"비용|가격|금액|요금|얼마|만\s?원|시세|가성비"),
    ("준비물·서류", r"준비물|서류|챙길|필요한\s?것"),
    ("방법·절차", r"방법|절차|순서|신청|하는\s?법|단계|과정"),
    ("기간·일정", r"기간|일정|마감|언제|날짜|방송\s?시간|시간표"),
    ("주의사항", r"주의|조심|실수|피해야|부작용"),
    ("장단점·비교", r"장단점|장점|단점|비교|차이"),
    ("선택 팁·추천", r"추천|고르는|고르기|선택\s?팁|순위|TOP\s?\d|베스트"),
    ("후기·경험", r"후기|리뷰|솔직|경험|내돈내산"),
    ("효과·혜택", r"효과|효능|혜택|좋은\s?점"),
    ("최종 선택·결과", r"최종|결말|결과|커플\s?성사|선택"),
    ("인물 정보", r"나이|직업|프로필|인스타|고향"),
    ("근황·이후 소식", r"근황|현재|이후|열애|결혼|결별"),
    ("회차·출연진", r"\d+\s?회|회차|출연진|출연자|\d+\s?기"),
]
FACET_RE = [(label, re.compile(pattern, re.I)) for label, pattern in FACETS]
POST_ANCHOR = re.compile(r'<a\b[^>]*href="(https?://(?:m\.)?blog\.naver\.com/([A-Za-z0-9_-]+)/(\d{6,})[^"]*)"[^>]*>'
                         r"(.*?)</a>", re.S | re.I)


def parse_snippets(page):
    """Each blog post shown on a Naver search page -> its visible text (title + description).
    {(blog_id, log_no): text}, in the order shown."""
    out = OrderedDict()
    for m in POST_ANCHOR.finditer(page or ""):
        blog_id, log_no, inner = m.group(2).lower(), m.group(3), m.group(4)
        if blog_id in ("postview", "prologue", "postlist"):
            continue
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", inner))).strip()
        if len(text) >= 4:
            key = (blog_id, log_no)
            out[key] = (out.get(key, "") + " " + text).strip()
    return out


def facets(texts, keyword="", top=7):
    """[(label, posts that mention it, posts)] for the items at least 2 posts (and 20% of them) talk about."""
    texts = [t for t in texts if t]
    kw = keywords.squash(keyword)
    counts = []
    for label, pattern in FACET_RE:
        # words that are part of the keyword itself say nothing ("신청" in "청년도약계좌 신청")
        hits = sum(1 for t in texts if any(keywords.squash(m.group(0)) not in kw for m in pattern.finditer(t)))
        if hits >= 2 and hits >= len(texts) * 0.2:
            counts.append((label, hits, len(texts)))
    counts.sort(key=lambda x: -x[1])
    return counts[:top]


def points(keyword):
    """The common items for this keyword from the Naver blog tab and main search ([] when Naver can't be reached)."""
    posts = OrderedDict()
    for params in ({"ssc": "tab.blog.all", "query": keyword}, {"where": "nexearch", "query": keyword}):
        r = keywords._get("https://search.naver.com/search.naver", params=params)
        if r:
            for key, text in parse_snippets(r.text).items():
                posts.setdefault(key, text)
    return facets(list(posts.values())[:15], keyword)


def prompt(found):
    """The [AI 브리핑·상위 글 공통 항목] part of the writing prompt."""
    if not found:
        return ("[AI 브리핑·상위 글 공통 항목] 가져오지 못함 — 이 키워드로 검색하는 사람이 가장 많이 찾는 핵심 정보 항목"
                "(정의, 기준, 비용, 준비물, 절차, 주의사항, 선택 팁 등 중 맞는 것)을 직접 골라 소제목으로 구성하세요.\n")
    items = ", ".join(f"{label}({hits}/{total}곳)" for label, hits, total in found)
    return (f"[AI 브리핑·상위 글 공통 항목 — 네이버 상위 글들이 함께 다루는 것] {items}\n"
            "→ 조사 메모로 답할 수 있는 항목은 빠짐없이 소제목별로 다루세요 (메모에 없는 내용은 지어내지 않기).\n")


def labels(found):
    return [label for label, _, _ in found or []]
