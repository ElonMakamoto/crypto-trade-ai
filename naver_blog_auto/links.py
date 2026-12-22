"""Internal links (내 블로그 다른 글): up to 2 of this blog's own published posts that continue the new post's
topic, put in the body (middle, and lower part before the 3-line summary) with one sentence on why to open them.

Only real posts from this account's own history are offered, by number; the AI picks numbers and writes the
reasons, and the app puts the real address back. No address is ever made up, and there is no
'[함께보면 좋은 글]' list at the end of the post. ⚙ 글 설정 → '내 글 링크: 넣지 않기' turns it off.
"""
import json
import re

import config
import keywords
import seo

POST_URL = re.compile(r"https?://(?:m\.)?blog\.naver\.com/([A-Za-z0-9_-]+)/(\d{6,})")
# two-letter pieces that show up in titles of every topic: they don't make two posts related
STOP = {"이유", "방법", "정리", "후기", "추천", "확인", "주의", "기준", "가지", "결국", "진짜", "하는", "있는", "까지",
        "에서", "으로", "했던", "하기", "한번", "정보", "소식", "이야기", "야기", "사람", "최근", "오늘", "요즘", "총정",
        "리뷰", "솔직", "직후", "모음", "차이", "비교", "조건", "신청"}
MIN_SCORE = 2  # shared topic pieces (+1 for the same app category)
FALLBACK_SCORE = 3  # the AI picked none: still link posts this close


def _parts(text):
    parts = set()
    for word in re.findall(r"[가-힣A-Za-z0-9]{2,}", text or ""):
        parts |= {word[i:i + 2].lower() for i in range(len(word) - 1)}
    return {p for p in parts if p not in STOP and not p.isdigit()}


def post_url(item):
    """The canonical address of a published post in the history, or "" when it doesn't look like a real post."""
    url = item.get("url") or ""
    m = POST_URL.search(url)
    if m and m.group(1).lower() not in ("postview", "postlist", "prologue"):
        return f"https://blog.naver.com/{m.group(1)}/{m.group(2)}"
    blog, no = re.search(r"blogId=([A-Za-z0-9_-]+)", url), re.search(r"logNo=(\d{6,})", url)
    if blog and no:
        return f"https://blog.naver.com/{blog.group(1)}/{no.group(1)}"
    if url and item.get("blog_id") and str(item.get("log_no") or "").isdigit():
        return f"https://blog.naver.com/{item['blog_id']}/{item['log_no']}"
    return ""


def _topic_of(item):
    if item.get("topic"):
        return item["topic"]
    try:
        return json.loads(open(item["json"], encoding="utf-8").read()).get("topic") or ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def enabled(account):
    return (account or {}).get("INTERNAL_LINKS", config.AUTO) != "off"


def candidates(aid, keyword, topic=None, items=None, setting=None, limit=6):
    """This blog's published posts closest to the keyword, best first: [{"no", "url", "title", "keyword", "score"}]."""
    if (setting or config.load_account(aid).get("INTERNAL_LINKS", config.AUTO)) == "off":
        return []
    new = _parts(keyword)
    if not new:
        return []
    items = config.load_history(aid) if items is None else items
    seen, found = {keywords.squash(keyword)}, []
    for age, item in enumerate(reversed(items[-120:])):  # newest first
        url = post_url(item)
        if item.get("draft") or not url or url in seen or keywords.squash(item.get("keyword")) in seen:
            continue
        shared = new & _parts(f"{item.get('keyword', '')} {item.get('title', '')}")
        score = len(shared)
        if score and topic and topic not in (config.AUTO, "hot", "custom") and age < 60 and _topic_of(item) == topic:
            score += 1
        if score >= MIN_SCORE:
            seen |= {url, keywords.squash(item.get("keyword"))}
            found.append({"url": url, "title": item.get("title") or item.get("keyword", ""),
                          "keyword": item.get("keyword", ""), "score": score, "age": age})
    found.sort(key=lambda c: (-c["score"], c["age"]))
    return [dict(c, no=i) for i, c in enumerate(found[:limit], 1)]


def prompt(cands):
    """The [내 블로그의 관련 글] part of the writing prompt (numbers only — the AI never sees or writes addresses)."""
    if not cands:
        return ("[내 블로그의 관련 글] 없음 — internal_links는 빈 배열로 두고, link_topics에 다음에 쓰면 이 글과 이어질 "
                "관련 주제 2개를 적으세요 (본문에는 링크 자리표시를 쓰지 않음).\n")
    lines = "\n".join(f"{c['no']}. {c['title']}" for c in cands)
    return ("[내 블로그의 관련 글 — internal_links에는 이 번호와 이유만]\n" + lines +
            "\n→ 이 주제와 정말 이어지는 글을 최대 2개 골라, 그 글을 눌러 볼 이유를 한 문장씩 쓰세요 "
            "(이어지는 글이 없으면 빈 배열).\n")


def picks(value):
    """The AI's internal_links answer -> [{"no": int, "reason": str}] (anything malformed is dropped)."""
    out = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict):
            no, reason = item.get("no") or item.get("index") or item.get("번호"), item.get("reason") or ""
        else:
            no, reason = item, ""
        try:
            no = int(str(no).strip().rstrip("."))
        except (TypeError, ValueError):
            continue
        out.append({"no": no, "reason": re.sub(r"\s+", " ", str(reason)).strip()})
    return out[:3]


DEFAULT_REASONS = ["이어지는 이야기는 예전에 정리해 둔 이 글에 더 자세히 있어요.",
                   "앞뒤 흐름이 궁금하다면 먼저 정리해 둔 이 글도 확인해 보세요."]
URL_RE = re.compile(r"https?://\S+|www\.\S+")


def _reason(text, i):
    text = re.sub(r"\s+", " ", URL_RE.sub("", seo.clean(text))).strip(" -·:👉")
    if not (8 <= len(text) <= 90) or re.search(r"클릭|함께\s?보면\s?좋은|\[|\]", text):
        return DEFAULT_REASONS[i % len(DEFAULT_REASONS)]
    return text


def resolve(post, cands):
    """The AI's picks -> the links to put in the post: [{"url", "title", "reason", "place": middle|bottom}].
    When the AI picked none, the closest posts still go in (if they are clearly related)."""
    by_no = {c["no"]: c for c in cands}
    chosen = []
    for item in post.get("internal_links") or []:
        cand = by_no.get(item.get("no"))
        if cand and all(cand["url"] != c["url"] for c, _ in chosen):
            chosen.append((cand, item.get("reason", "")))
    if not chosen:
        chosen = [(c, "") for c in cands[:2] if c["score"] >= FALLBACK_SCORE]
    return [{"url": c["url"], "title": c["title"], "reason": _reason(reason, i),
             "place": "middle" if i == 0 else "bottom"} for i, (c, reason) in enumerate(chosen[:2])]


def placeholder(post):
    """What the spec writes as [내부링크 삽입 위치: 추천 주제] — shown in the preview and the log only."""
    topics = [t for t in post.get("link_topics") or [] if t]
    return f"[내부링크 삽입 위치: 추천 주제] {' / '.join(topics)}" if topics else "[내부링크 삽입 위치: 추천 주제] -"
