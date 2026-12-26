"""Search data from Naver and Google: related searches, autocomplete, trends, news, and where our posts rank.

Autocomplete and related searches are what real people type, so the writer always works them into the post.
Every function returns [] / None when a site can't be reached, so a round never fails because of them.
"""
import html
import re
import xml.etree.ElementTree as ET
from collections import OrderedDict
from urllib.parse import quote, unquote_plus

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.6"}


def _get(url, **kw):
    try:
        r = requests.get(url, headers=HEADERS, timeout=15, **kw)
        return r if r.ok else None
    except requests.RequestException:
        return None


def norm(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def squash(text):
    return re.sub(r"\s+", "", (text or "").lower())


# ---------------------------------------------------------------- Naver
def parse_naver_autocomplete(data):
    """The autocomplete JSON -> phrases. Tolerates the old and new answer layouts."""
    out = []

    def first_string(entry):
        if isinstance(entry, str):
            return entry
        if isinstance(entry, list) and entry:
            return first_string(entry[0])
        if isinstance(entry, dict):
            return entry.get("keyword") or entry.get("query") or entry.get("value")
        return None

    for group in data.get("items", []) if isinstance(data, dict) else []:
        for entry in group if isinstance(group, list) else [group]:
            phrase = first_string(entry)
            if phrase and isinstance(phrase, str) and len(phrase) <= 40:
                out.append(html.unescape(phrase).strip())
    return list(OrderedDict.fromkeys(p for p in out if p))


def naver_autocomplete(query):
    r = _get("https://ac.search.naver.com/nx/ac", params={
        "q": query, "con": "1", "frm": "nv", "ans": "2", "r_format": "json", "r_enc": "UTF-8", "r_unicode": "0",
        "t_koreng": "1", "run": "2", "rev": "4", "q_enc": "UTF-8", "st": "100"})
    if not r:
        return []
    try:
        return parse_naver_autocomplete(r.json())
    except ValueError:
        return []


def parse_naver_related(page):
    """'연관검색어' / '함께 많이 찾는' phrases from a Naver search result page."""
    found = []
    blocks = re.findall(r'(?:related_srch|lst_related|relatedSearch|related-keyword|fds-comps-keyword)(.{0,20000})',
                        page, re.S)
    for block in blocks[:3]:
        for pattern in (r'class="tit"[^>]*>(.*?)</div>', r'class="keyword"[^>]*>(?:\s*<[^>]+>)*\s*([^<]{2,40})<',
                        r'data-keyword="([^"]{2,40})"'):
            for raw in re.findall(pattern, block, re.S):
                text = html.unescape(re.sub(r"<[^>]+>", "", raw)).strip()
                if 2 <= len(text) <= 40 and not text.startswith(("연관", "관련")):
                    found.append(text)
        if found:
            break
    return list(OrderedDict.fromkeys(found))[:15]


def parse_search_links(page, query):
    """Searches the result page links to (its own "query=" links) that share words with the query. Doesn't depend
    on Naver's class names, which change often."""
    found = []
    for raw in re.findall(r'href="[^"]*?[?&](?:amp;)?query=([^"&#]{2,300})', page or ""):
        text = re.sub(r"\s+", " ", unquote_plus(html.unescape(raw))).strip()
        if 2 <= len(text) <= 30 and squash(text) != squash(query) and _overlap(text, query) >= 0.5 \
                and not re.search(r"[:\"|+]", text):
            found.append(text)
    return list(OrderedDict.fromkeys(found))[:15]


def naver_related(query):
    r = _get("https://search.naver.com/search.naver", params={"where": "nexearch", "query": query})
    if not r:
        return []
    return list(OrderedDict.fromkeys(parse_naver_related(r.text) + parse_search_links(r.text, query)))[:15]


BLOG_LINK = re.compile(r"https?://(?:m\.)?blog\.naver\.com/([A-Za-z0-9_-]+)/(\d{6,})")


def parse_blog_results(page):
    """Blog posts in a search result page, in the order shown: [(blog_id, log_no), ...]."""
    seen = OrderedDict()
    for blog_id, log_no in BLOG_LINK.findall(page):
        if blog_id.lower() not in ("postview", "prologue", "postlist"):
            seen.setdefault((blog_id.lower(), log_no), None)
    return list(seen)


def naver_rank(keyword, blog_id, log_no=None):
    """Where our blog shows for this keyword: blog tab rank (1 = top) and whether it's on the main search page.
    None values when Naver can't be reached."""
    result = {"blog_rank": None, "main_page": None}
    if not blog_id:
        return result
    blog_id = blog_id.lower()
    r = _get("https://search.naver.com/search.naver", params={"ssc": "tab.blog.all", "query": keyword})
    if r:
        posts = parse_blog_results(r.text)
        result["blog_rank"] = 0  # 0 = not in the first page
        for i, (bid, no) in enumerate(posts, 1):
            if bid == blog_id and (not log_no or no == str(log_no)):
                result["blog_rank"] = i
                break
    r = _get("https://search.naver.com/search.naver", params={"where": "nexearch", "query": keyword})
    if r:
        result["main_page"] = any(bid == blog_id and (not log_no or no == str(log_no))
                                  for bid, no in parse_blog_results(r.text))
    return result


# ---------------------------------------------------------------- Google
def google_suggest(query):
    r = _get("https://suggestqueries.google.com/complete/search",
             params={"client": "firefox", "hl": "ko", "gl": "kr", "ie": "UTF-8", "oe": "UTF-8", "q": query})
    if not r:
        return []
    try:
        import json

        data = json.loads(r.content.decode("utf-8", errors="replace"))
        return [s.strip() for s in data[1] if isinstance(s, str) and s.strip()][:15]
    except (ValueError, IndexError, TypeError):
        return []


def _rss_titles(url, limit=15):
    r = _get(url)
    if not r:
        return []
    try:
        root = ET.fromstring(r.content)
    except ET.ParseError:
        return []
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        date = (item.findtext("pubDate") or "").strip()
        if title:
            out.append({"title": html.unescape(title), "date": date[:16]})
        if len(out) >= limit:
            break
    return out


def trending():
    """Today's rising searches in Korea (Google Trends)."""
    return [x["title"] for x in _rss_titles("https://trends.google.com/trending/rss?geo=KR", 20)]


def news(query, limit=10, days=14):
    """Recent Korean news headlines about the query (Google News), newest first; used as fresh source material."""
    items = _rss_titles(
        f"https://news.google.com/rss/search?q={quote(query + f' when:{days}d')}&hl=ko&gl=KR&ceid=KR:ko", limit)
    if not items and days < 60:
        items = news(query, limit, 60)
    return items


def top_news(limit=20):
    """Today's top stories in Korea (Google News front page)."""
    return [x["title"] for x in _rss_titles("https://news.google.com/rss?hl=ko&gl=KR&ceid=KR:ko", limit)]


# ---------------------------------------------------------------- related searches, merged
def _overlap(phrase, keyword):
    """Share of the keyword's two-letter pieces that the phrase also has (0..1)."""
    k, p = squash(keyword), squash(phrase)
    grams = {k[i:i + 2] for i in range(len(k) - 1)} or {k}
    return sum(1 for g in grams if g in p) / len(grams)


def related(keyword):
    """Related searches for a keyword from Naver (autocomplete + related searches) and Google (autocomplete).
    Returns {"naver": [...], "google": [...], "ranked": [...]} — ranked is merged, best first."""
    naver = naver_autocomplete(keyword) + naver_autocomplete(keyword + " ")
    naver_rel = naver_related(keyword)
    google = google_suggest(keyword) + google_suggest(keyword + " ")
    result = merge(keyword, naver, naver_rel, google)
    words = keyword.split()
    if len(best(keyword, result["ranked"], 6)) < 6 and len(words) >= 2:
        # a long keyword has few suggestions of its own: ask for its shorter forms too
        for head in dict.fromkeys((" ".join(words[:-1]), words[0])):
            if len(head) >= 2:
                naver += naver_autocomplete(head)
                google += google_suggest(head)
        result = merge(keyword, naver, naver_rel, google)
    return result


def best(keyword, ranked, n=6):
    """The related searches a post must contain: really about this keyword (they share its words), and each search
    only once ("조건 신청" and "신청 조건" are the same)."""
    words = [squash(w) for w in keyword.split() if len(w) >= 2]
    out, seen = [], {frozenset(norm(keyword).split())}
    for phrase in ranked:
        key = frozenset(norm(phrase).split())
        close = _overlap(phrase, keyword) >= 0.5 or (words and words[0] in squash(phrase))
        if close and key not in seen:
            seen.add(key)
            out.append(phrase)
    return out[:n]


def merge(keyword, naver, naver_rel, google):
    scores, shown = {}, {}
    for weight, items in ((3.0, naver), (3.0, naver_rel), (2.0, google)):
        for i, phrase in enumerate(items):
            key = squash(phrase)
            if not key or key == squash(keyword) or len(phrase) > 30:
                continue
            closeness = _overlap(phrase, keyword)
            score = (weight - i * 0.05) * (1.0 if closeness >= 0.5 else 0.5)
            scores[key] = scores.get(key, 0) + score
            shown.setdefault(key, norm(phrase))
    ranked = [shown[k] for k in sorted(scores, key=lambda k: -scores[k])]
    return {"naver": list(OrderedDict.fromkeys(naver + naver_rel)), "google": list(OrderedDict.fromkeys(google)),
            "ranked": ranked[:20]}


NAVER_ARTICLE = re.compile(r"https?://n\.news\.naver\.com/(?:mnews/)?article/\d+/\d+|"
                           r"https?://(?:m\.)?entertain\.naver\.com/(?:now/)?article/\d+/\d+|"
                           r"https?://(?:m\.)?sports\.news\.naver\.com/[^\"'\s]*?oid=\d+[^\"'\s]*?aid=\d+")


def naver_news_articles(query, limit=10):
    """News articles about the query from Naver News search (best matches, then newest): Naver's own article pages (uniform
    photos and outlet names) plus the outlets' original links."""
    r = _get("https://search.naver.com/search.naver", params={"where": "news", "query": query, "sort": "0"})
    newest = _get("https://search.naver.com/search.naver", params={"where": "news", "query": query, "sort": "1"})
    page = html.unescape("\n".join(x.text for x in (r, newest) if x))  # best matches first, then the newest
    if not page:
        return []
    links = [m.group(0) for m in NAVER_ARTICLE.finditer(page)]
    links += re.findall(r'href="(https?://[^"]+)"[^>]*class="[^"]*news_tit', page)
    return list(OrderedDict.fromkeys(links))[:limit]


def article_text(url, limit=1800):
    """The body text of a news article page (Naver News article layout first, then common layouts)."""
    r = _get(url)
    if not r:
        return "", ""
    page = r.text
    title = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', page)
    body = None
    for pattern in (r'<article[^>]+id="dic_area"[^>]*>(.*?)</article>', r'<div[^>]+id="dic_area"[^>]*>(.*?)</div>',
                    r'<div[^>]+class="article_view"[^>]*>(.*?)</section>',
                    r'<div[^>]+id="articeBody"[^>]*>(.*?)</div>', r'<article[^>]*>(.*?)</article>',
                    r'<div[^>]+(?:id|class)="[^"]*(?:article[_-]?(?:body|view|content)|news_?body)[^"]*"[^>]*>(.*?)</div>'):
        m = re.search(pattern, page, re.S | re.I)
        if m and len(re.sub(r"<[^>]+>", "", m.group(1)).strip()) > 200:
            body = m.group(1)
            break
    if not body:
        return (html.unescape(title.group(1)) if title else ""), ""
    body = re.sub(r"<(script|style|figure|figcaption)[^>]*>.*?</\1>", " ", body, flags=re.S | re.I)
    body = re.sub(r"<br\s*/?>", "\n", body, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", body))
    text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()
    return (html.unescape(title.group(1)) if title else ""), text[:limit]


def about(text, keyword):
    """Is this title / text about the keyword? (at least half of its two-letter pieces)"""
    return _overlap(text, keyword) >= 0.5


def bing_news_links(query, limit=10):
    """Original article links from Bing News (RSS, Korean market)."""
    from urllib.parse import parse_qs, urlparse

    r = _get("https://www.bing.com/news/search", params={"q": query, "format": "rss", "setlang": "ko", "cc": "KR",
                                                          "mkt": "ko-KR"})
    if not r:
        return []
    links = []
    for raw in re.findall(r"<link>(.*?)</link>", r.text, re.S):
        link = html.unescape(raw.strip())
        if "apiclick" in link:
            link = (parse_qs(urlparse(link).query).get("url") or [""])[0]
        if link.startswith("http") and "bing.com" not in link:
            links.append(link)
    return list(OrderedDict.fromkeys(links))[:limit]


def daum_news_links(query, limit=10):
    """Daum News article pages (v.daum.net) for the query, newest first."""
    r = _get("https://search.daum.net/search", params={"w": "news", "q": query, "sort": "recency"})
    if not r:
        return []
    return list(OrderedDict.fromkeys(re.findall(r"https?://v\.daum\.net/v/\d{10,}", r.text)))[:limit]


def news_article_links(query, limit=10):
    """News article pages about the query from Naver News, Daum News and Bing News (deduplicated), with a count
    per source in the log. Empty only if every source failed."""
    found = {"네이버": naver_news_articles(query, limit), "다음": daum_news_links(query, limit),
             "Bing": bing_news_links(query, limit)}
    links = []
    for i in range(limit):  # interleave so one blocked source doesn't leave only one outlet
        for items in found.values():
            if i < len(items):
                links.append(items[i])
    print("   기사 찾기: " + ", ".join(f"{k} {len(v)}개" for k, v in found.items()))
    return list(OrderedDict.fromkeys(links))[:limit]
