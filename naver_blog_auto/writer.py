"""The writer: picks a keyword, researches it, and writes a Naver-SEO blog post with Gemini.

The writing rules are the naver-seo-writer skill (skills/naver-seo-writer/SKILL.md), a Korean Naver version of
the content-engine skill. It is sent to Gemini as the system instruction, so editing that file changes how
every post is written. A copy at %APPDATA%\\NaverBlogAuto\\skill.md overrides the bundled one.
"""
import json
import re

import audit
import briefing
import config
import diary
import gemini
import keywords
import links
import seo

MAX_REVISIONS = 2
GOOD_SCORE = 85
COPY_LIMIT = 0.30  # similarity to an earlier post above this = rewrite


def system_prompt(account=None):
    if account and diary.is_diary(account):
        # the diary rules come last: they win over the editor and 2027 rules where those ask for an article
        return "\n\n".join((audit.with_rules(""), diary.rules()))
    custom = config.DATA_DIR / "skill.md"
    path = custom if custom.exists() else config.SKILL_FILE
    try:
        text = re.sub(r"^---.*?---\s*", "", path.read_text(encoding="utf-8"), flags=re.S)  # drop the front matter
    except OSError:
        text = ""
    return audit.with_rules(text)  # + the editor rules and the 2027 Naver search rules


def label(kind, value):
    return config.CHOICES[kind].get(value, value)


def is_auto(value):
    return not value or value == config.AUTO


# ---------------------------------------------------------------- topic
def topic_text(account):
    detail = account.get("TOPIC_DETAIL", "").strip()
    topic = account.get("TOPIC", config.AUTO)
    if topic in ("custom",) or (is_auto(topic) and detail):
        return detail
    base = label("TOPIC", topic) if not is_auto(topic) else ""
    return f"{base} — {detail}" if base and detail else base or detail


def ensure_topic(aid, account):
    """'Auto' topic: the AI picks one niche once and the account keeps it (Naver's C-Rank rewards blogs that stay
    on one topic). The two accounts get different niches."""
    if topic_text(account):
        return topic_text(account)
    others = [topic_text(config.load_account(o)) for o in config.other_accounts(aid)]
    trend = keywords.trending()[:15]
    answer = gemini.generate_json(
        "새 네이버 블로그의 주제(니치)를 하나 정해 주세요.\n"
        "조건: 검색 수요가 꾸준하고, 정보성 글을 매일 1~2개 쓸 수 있고, 애드포스트·체험단 등 수익화가 쉬운 주제. "
        "너무 넓지 않게 (예: '재테크' 대신 '사회초년생 재테크·절약').\n"
        f"다른 계정이 이미 쓰는 주제(겹치지 않게): {others or '없음'}\n"
        f"요즘 한국 인기 검색어(참고만): {', '.join(trend) or '알 수 없음'}\n"
        f"글쓴이 소개: {account.get('PERSONA') or '없음'}\n"
        'JSON으로만 답하세요: {"topic": "주제 (20자 이내)", "reason": "고른 이유 한 줄"}',
        temperature=0.9)
    topic = str(answer.get("topic", "")).strip()[:40] or "생활 정보·꿀팁"
    print(f"🧭 AI가 고른 블로그 주제: {topic} — {answer.get('reason', '')}")
    account["TOPIC_DETAIL"] = topic
    config.save_account(aid, {"TOPIC_DETAIL": topic})
    return topic


# ---------------------------------------------------------------- keyword
def used_keywords(aid, days_other=30):
    """Keywords this account already posted, plus the other account's recent ones (no duplicate posts)."""
    import time

    used = {keywords.squash(h.get("keyword")) for h in config.load_history(aid)}
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - days_other * 86400))
    for other in config.other_accounts(aid):
        used |= {keywords.squash(h.get("keyword")) for h in config.load_history(other) if h.get("time", "") >= cutoff}
    return used


def queued_keyword(aid, account):
    used = used_keywords(aid)
    for line in account.get("KEYWORDS", "").splitlines():
        kw = line.strip().lstrip("-•*").strip()
        if kw and not kw.startswith("#") and keywords.squash(kw) not in used:
            return kw
    return None


def auto_keyword(aid, account):
    """The AI picks the next keyword, hot and recent first: today's rising searches and news (Google Trends,
    Google News) connected to the blog's topic, checked against real searches (Naver/Google autocomplete),
    not posted before, leaning toward what already ranked well for this blog."""
    hot_only = account.get("TOPIC") == "hot"
    topic = "분야 상관없이 지금 한국에서 가장 화제인 것" if hot_only else ensure_topic(aid, account)
    history = config.load_history(aid)
    used = used_keywords(aid)
    good = [h["keyword"] for h in history if h.get("blog_rank") and 0 < h["blog_rank"] <= 10][-10:]
    weak = [h["keyword"] for h in history if h.get("blog_rank") == 0][-10:]
    trend = keywords.trending()[:25]
    if hot_only:
        headlines = keywords.top_news(20)
    else:
        import story

        # one news search per seed word of the category ("재테크", "금리" ...): the whole label finds nothing
        found = [h["title"] for seed in story.topic_info(aid, account)["seeds"][:5]
                 for h in keywords.news(seed, 6, days=3)]
        headlines = list(dict.fromkeys(found))[:25]
    print(f"🔥 지금 뜨는 것: 인기 검색어 {len(trend)}개, 최근 뉴스 {len(headlines)}개")
    seeds = gemini.generate_json(
        f"네이버 블로그 주제: {topic}\n"
        f"오늘 한국 인기 급상승 검색어: {', '.join(trend) or '알 수 없음'}\n"
        f"최근 3일 뉴스 제목:\n" + "\n".join(f"- {h}" for h in headlines[:25]) + "\n"
        f"이미 쓴 키워드(다시 쓰지 않음): {', '.join(h['keyword'] for h in history[-40:]) or '없음'}\n"
        f"검색 상위에 오른 키워드(이런 방향을 더): {', '.join(good) or '아직 없음'}\n"
        "지금 사람들이 네이버에 막 검색하기 시작한 '핫한' 검색어 8개를 만들어 주세요. 위 인기 검색어·뉴스 중 이 "
        "블로그 주제와 연결되는 것 위주 (최신 화제 6개 + 꾸준히 검색되는 것 2개). 사람들이 실제로 치는 짧은 "
        "검색어(2~3단어).\n"
        'JSON으로만: {"seeds": ["...", "..."]}', temperature=0.9).get("seeds", [])
    candidates = []
    for seed in [s for s in seeds if isinstance(s, str)][:8]:
        for phrase in [seed] + keywords.naver_autocomplete(seed)[:8] + keywords.google_suggest(seed)[:5]:
            if keywords.squash(phrase) not in used and 2 <= len(phrase) <= 25:
                candidates.append(phrase)
    candidates = list(dict.fromkeys(candidates))[:70]
    print(f"🔎 실제 검색어 후보 {len(candidates)}개 (네이버·구글 자동완성)")
    answer = gemini.generate_json(
        f"네이버 블로그 주제: {topic}\n"
        f"실제 검색어 후보:\n{json.dumps(candidates, ensure_ascii=False)}\n"
        f"오늘 인기 검색어: {', '.join(trend[:15]) or '알 수 없음'}\n"
        f"이미 쓴 키워드: {', '.join(h['keyword'] for h in history[-40:]) or '없음'}\n"
        f"상위 노출된 키워드: {', '.join(good) or '없음'} / 노출 안 된 키워드: {', '.join(weak) or '없음'}\n"
        "다음 글의 메인 키워드 하나를 고르세요. 1순위: 지금 막 화제라 검색이 몰리고 있는 것 (최신성). "
        "그 다음: 검색 의도가 분명함, 2~4단어(너무 넓은 한 단어는 피함), 조사한 사실로 쓸모 있는 글을 쓸 수 있음, "
        "이미 쓴 것과 겹치지 않음. 후보가 비어 있으면 같은 기준으로 직접 만드세요.\n"
        'JSON으로만: {"keyword": "...", "reason": "한 줄"}', temperature=0.7)
    keyword = str(answer.get("keyword", "")).strip()
    if not keyword:
        raise gemini.GeminiError("AI가 키워드를 고르지 못했어요.")
    print(f"🎯 AI가 고른 키워드: {keyword} — {answer.get('reason', '')}")
    return keyword


def next_keyword(aid, account):
    keyword = queued_keyword(aid, account)
    if keyword:
        print(f"🎯 키워드 목록에서: {keyword}")
        return keyword
    if account.get("AUTO_KEYWORDS", "1") == "1":
        return auto_keyword(aid, account)
    raise ValueError("키워드 목록에 남은 키워드가 없습니다. 키워드를 더 넣거나 'AI가 알아서 고르기'를 켜 주세요.")


# ---------------------------------------------------------------- research
def research(keyword, related):
    """Fresh facts for the post: Gemini with Google Search, plus recent news headlines."""
    notes = gemini.research(
        f"네이버 블로그에 '{keyword}' 글을 쓰려고 합니다. 구글 검색으로 최신 정보를 조사해서 한국어 메모로 정리해 주세요.\n"
        f"함께 다룰 연관검색어: {', '.join(related[:10]) or '없음'}\n"
        "- 검색한 사람이 가장 알고 싶은 답\n- 핵심 사실, 숫자, 금액, 날짜, 조건, 절차 (출처 기관·매체 이름과 함께)\n"
        "- 최근 1~2주 사이의 새 소식이 있으면 맨 먼저, 날짜와 함께\n- 헷갈리기 쉬운 점, 주의할 점\n"
        "확인되지 않은 내용은 쓰지 말고, 날짜가 중요한 정보는 기준 날짜를 적어 주세요. 1,500자 안팎.")
    # the articles themselves: real facts even when the Google-search research isn't available
    import naver

    read = 0
    for url in naver.find_articles(keyword, 10)[:8]:
        title, text = keywords.article_text(url)
        if len(text) >= 200 and keywords.about(title + " " + text, keyword):
            notes += f"\n\n[기사 {read + 1}] {title}\n{text}"
            read += 1
            if read >= 3:
                break
    print(f"   관련 기사 본문 {read}개를 읽었어요")
    headlines = keywords.news(keyword, 8)
    if headlines:
        notes += "\n\n[최근 뉴스 제목]\n" + "\n".join(f"- {h['title']} ({h['date']})" for h in headlines)
    return notes.strip()


# ---------------------------------------------------------------- writing
FORMAT = """JSON으로만 답하세요. 형식:
{
 "search_intent": "정보형|방법형|비교형|구매형|이슈형 중 하나",
 "angle": "이 글이 주는 핵심 답 한 문장",
 "style": "실제로 쓴 글 스타일", "tone": "실제로 쓴 말투",
 "title_candidates": [{"type": "홈판형", "title": "숫자·리스트·문제 해결형 (꼭 확인할 N가지 / N가지 기준 / TOP N)"},
                      {"type": "정보형", "title": "무엇을 정리했는지 한눈에 보이는 제목"},
                      {"type": "후킹형", "title": "궁금증·문제 해결형 제목"}],
 "title": "위 후보 중 클릭률이 가장 높을 제목 그대로 (메인 키워드 딱 1번)",
 "intro": ["첫 1~2문장: 인사·날씨·잡담 없이 [작성자 실적·차별점](있으면) 또는 이 글을 끝까지 읽으면 얻는 핵심 이득을 바로 (메인 키워드 포함)", "왜 중요한지 구체적인 사실", "무엇을 어떤 순서로 정리했는지, 본문으로 넘어가기"],
 "quick_take": "한줄 요약: 도입부 바로 뒤에 들어갈, 그것만 읽어도 답이 되는 2~3문장 (40~200자)",
 "primary_keyword": "핵심 검색어", "secondary_keywords": ["보조 검색어 3~8개"],
 "sections": [
   {"heading": "질문형 또는 핵심 요약형 소제목", "paragraphs": ["두괄식: 결론 한 문장으로 시작 → 근거·기준·숫자·예시", "문단"], "bullets": ["목록 항목 (없으면 빈 배열)"],
    "image": {"query_en": "English words for a REAL photo of what this section is about (specific names)", "points": ["카드 문구 1 (본문에 이미 쓴 핵심만)", "카드 문구 2"],
              "caption": "사진 아래 설명 한 문장 (키워드 자연스럽게)"}}
 ],
 "summary": ["핵심 3줄 요약 1 (40자 안팎)", "2", "3"],
 "outro": ["마무리 1~2문장 + 과하지 않은 행동 유도 1문장 (댓글로 생각 나누기·저장해 두기 — 공감·이웃추가 부탁 금지)"],
 "tags": ["추천 해시태그 5~7개, 띄어쓰기·# 없이"],
 "internal_links": [{"no": 1, "reason": "[내 블로그의 관련 글] 번호와, 그 글을 눌러 볼 구체적인 이유 한 문장 (없으면 빈 배열)"}],
 "link_topics": ["관련 글이 없을 때만: 다음에 쓰면 이 글과 이어질 주제 2개"],
 "share_line": "인스타그램 등에서 이 글로 들어오게 하는 짧은 공유 멘트 한 줄 (50자 안팎, 주소 없이)",
 "related_used": ["본문에 실제로 넣은 연관검색어들"],
 "photos": {"top": "English photo search words for the MAIN subject itself (e.g. the product, place, food, person or event by name)",
            "middle": "English words for a related real photo for the middle", "end": "English words for a real photo to close the post"},
 "thumbnail_title": "대표 이미지에 크게 넣을 제목 (16자 이내, 줄바꿈할 곳에 /)",
 "image_style": "minimal|pastel|dark|memo|magazine 중 글에 어울리는 것"
}
문단 안에서 강조할 단어는 **굵게** 표시하세요 (문단당 1번 이하)."""


VOICES = {
    "diary": diary.VOICE,
    "mom40": "40대 여성 블로거가 이웃에게 수다 떨듯 쓰는 친근한 해요체. '~더라고요', '~거든요', '~했어요', '저도 ~', "
             "'솔직히', '이건 좀 아쉽더라고요' 같은 말을 섞고, 공감하는 말과 가끔 감탄('와', '어머')을 과하지 않게. "
             "딱딱한 설명문이나 기사체는 절대 쓰지 않음",
}
STYLES = {
    "honest_review": "항상 리뷰하듯 쓰기: 첫인상(왜 관심이 갔는지) → 좋은 점 → 아쉬운 점 → 이런 분께 추천 → 총평 한 줄. "
                     "솔직한 내 의견과 느낌을 많이 넣는다. 단, 직접 사거나 가 보거나 써 본 경험은 [내 메모]에 있을 때만 "
                     "쓰고, 없으면 '찾아보고 비교해 보니', '후기들을 모아 보니' 시점으로 쓴다",
}


def _settings_text(account, n_images):
    length = account.get("LENGTH", config.AUTO)
    min_chars = seo.MIN_CHARS.get(length, seo.MIN_CHARS["auto"])
    pick = "자동 — 검색 의도에 맞게 직접 고르세요"
    return (
        f"[블로그 주제] {topic_text(account) or '자유'}\n"
        f"[글 스타일] {diary.STYLE if diary.is_diary(account) else pick if is_auto(account.get('STYLE')) else STYLES.get(account['STYLE'], label('STYLE', account['STYLE']))}\n"
        f"[말투] {pick if is_auto(account.get('TONE')) else VOICES.get(account['TONE'], label('TONE', account['TONE']))}\n"
        f"[분량] 공백 제외 {min_chars:,}자 이상 (공백 포함 약 {int(min_chars * 1.25):,}자 이상)"
        f"{' — 키워드에 맞게 더 길게 써도 됨' if is_auto(length) else ''}\n"
        f"[글쓴이] {account.get('PERSONA') or ('40대 여성 블로거, 살림하고 이것저것 꼼꼼히 찾아보는 사람' if account.get('TONE') in ('mom40', 'diary') else '정보를 꼼꼼히 정리해 주는 블로거')}\n"
        f"{authority_text(account)}"
        f"[내 메모 — 실제 경험·사실, 이것만 경험으로 쓸 수 있음]\n{account.get('MEMO') or '없음'}\n"
        f"[이미지] 글 맨 위·중간·맨 끝에 글 내용과 관련된 실제 사진이 들어감 (photos에 정확한 검색어) "
        f"→ 소제목은 4~6개\n"
        f"[이미지 스타일] {'자동 — 글에 어울리게' if is_auto(account.get('IMAGE_STYLE')) else account['IMAGE_STYLE']}"
    )


def authority_text(account):
    """[작성자 실적·차별점]: what the first 1-2 sentences may show (never made up)."""
    proof = (account.get("AUTHORITY") or "").strip()
    if proof:
        return f"[작성자 실적·차별점 — 첫 1~2문장에 바로 보여 주기, 여기 있는 것만] {proof}\n"
    if diary.is_diary(account):
        return "[작성자 실적·차별점] 없음 → 첫 문단은 오늘의 계기와 알게 된 핵심 답으로 (경력·경험 지어내기 금지)\n"
    return "[작성자 실적·차별점] 없음 → 첫 1~2문장에 이 글을 끝까지 읽으면 얻는 핵심 이득을 선언 (경력·숫자 지어내기 금지)\n"


def _normalize(post, keyword):
    def strings(value):
        if isinstance(value, str):
            return [value.strip()] if value.strip() else []
        return [str(v).strip() for v in value or [] if str(v).strip()]

    out = {k: post.get(k) for k in ("search_intent", "angle", "style", "tone", "image_style")}
    out["quick_take"] = re.sub(r"\s+", " ", str(post.get("quick_take", ""))).strip()
    out["primary_keyword"] = str(post.get("primary_keyword") or keyword).strip()
    out["secondary_keywords"] = strings(post.get("secondary_keywords"))[:8]
    out["title"] = re.sub(r"\s+", " ", seo.clean(str(post.get("title", "")))).strip()
    out["title_candidates"] = audit.title_candidates(post.get("title_candidates"))
    out["intro"], out["greeting_removed"] = audit.drop_greeting(strings(post.get("intro")), keyword)
    out["sections"] = []
    for s in post.get("sections") or []:
        if not isinstance(s, dict) or not str(s.get("heading", "")).strip():
            continue
        image = s.get("image") if isinstance(s.get("image"), dict) else {}
        out["sections"].append({
            "heading": str(s["heading"]).strip(), "paragraphs": strings(s.get("paragraphs")),
            "bullets": strings(s.get("bullets")),
            "image": {"query_en": str(image.get("query_en", "")).strip(), "points": strings(image.get("points"))[:3],
                      "query_ko": str(image.get("query_ko", "")).strip(),
                      "caption": str(image.get("caption", "")).strip()}})
    out["summary"] = strings(post.get("summary"))[:3]  # 핵심 3줄 요약
    out["faq"] = []  # no Q&A section
    out["outro"] = strings(post.get("outro"))
    tags = [re.sub(r"[\s#]", "", t) for t in strings(post.get("tags"))]
    main = keywords.squash(keyword)
    extra = [keywords.squash(x) for x in out["secondary_keywords"]]  # only to reach 5 tags
    tags = list(dict.fromkeys([main] + [t for t in tags if t]))
    out["tags"] = list(dict.fromkeys(tags + [t for t in extra if t and len(t) <= 20]))[:max(5, min(7, len(tags)))]
    out["internal_links"] = links.picks(post.get("internal_links"))
    out["link_topics"] = strings(post.get("link_topics"))[:3]
    out["share_line"] = one_line(post.get("share_line"))
    out["related_used"] = strings(post.get("related_used"))
    out["thumbnail_title"] = str(post.get("thumbnail_title") or out["title"]).strip()
    photos = post.get("photos") if isinstance(post.get("photos"), dict) else {}
    out["photos"] = {k: str(photos.get(k, "")).strip() for k in ("top", "middle", "end")}
    out["photo_kind"] = "news" if "news" in str(post.get("photo_kind", "")).lower() else "daily"
    if out["image_style"] not in ("minimal", "pastel", "dark", "memo", "magazine"):
        out["image_style"] = None
    out["title"] = audit.settle_title(out, keyword, 22, 42, front=True)
    return audit.scrub(out)


def one_line(value, limit=120):
    """The share line: one line, no address (the app adds the post's own address when copying)."""
    text = re.sub(r"https?://\S+|www\.\S+", "", seo.clean(str(value or "")))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _diary_marks(post, account):
    if diary.is_diary(account):
        post["mode"] = "diary"
        post["has_memo"] = bool((account.get("MEMO") or "").strip())
    return post


def _diary_context(account):
    if not diary.is_diary(account):
        return ""
    import story

    health = "[건강 글] 진단·처방·효과 단정 금지, '증상이 있으면 병원에서 상담' 한 줄 넣기.\n" if story.is_health(account) else ""
    return f"[오늘] {diary.date_line()[2:]} (날짜 줄은 앱이 맨 위에 넣으니 쓰지 않기)\n{health}"


def write(keyword, must, extra, notes, account, n_images, context=""):
    prompt = (
        f"[메인 키워드] {keyword}\n"
        f"[반드시 넣을 연관검색어 — 네이버·구글에서 실제로 검색되는 말, 되도록 원래 형태로 모두 넣기]\n"
        f"{', '.join(must) if must else '(수집 실패 — 사람들이 실제로 검색할 연관검색어 6개를 직접 정해서 넣고 related_used에 적기)'}\n"
        f"[추가 연관검색어 — 본문 곳곳에 자연스럽게]\n{', '.join(extra) or '없음'}\n"
        f"{_settings_text(account, n_images)}\n{_diary_context(account)}{context}\n"
        f"[조사 메모 — 사실은 여기서만]\n{notes or '조사 메모 없음: 확실히 아는 일반 상식만 쓰고, 날짜·금액처럼 바뀌는 정보는 확인 방법을 안내'}\n\n"
        + ("네이버 블로그에 올릴 오늘의 일기를 쓰세요. 일기형 규칙이 다른 규칙보다 우선입니다. " if diary.is_diary(account) else
           "스킬의 작성 순서와 품질 검사, 2027 네이버 검색 편집 규칙을 지켜 네이버 블로그 글을 쓰세요. ") +
        "첫 문장부터 인사 없이 핵심으로 시작하세요. 무엇보다 사람이 쓴 것처럼 자연스럽게: "
        + ("하루를 떠올리며 적듯" if diary.is_diary(account) else "실제 블로거가 친구에게 설명하듯") + " 흐름이 이어지게, 문장 길이를 섞고, 같은 어미를 반복하지 말고, 키워드는 "
        "티 나지 않게 넣으세요. Q&A(자주 묻는 질문) 부분은 쓰지 않습니다. 최근 소식이 있으면 도입부에서 먼저 "
        f"짚어 주세요.\n{diary.FORMAT if diary.is_diary(account) else FORMAT}")
    post = _normalize(gemini.generate_json(prompt, system=system_prompt(account), temperature=0.8), keyword)
    return _diary_marks(post, account)


def revise(post, keyword, must, notes, account, n_images, issues, context=""):
    prompt = (
        f"아래 네이버 블로그 글(JSON)을 고쳐 주세요. 메인 키워드: {keyword}\n"
        f"반드시 넣을 연관검색어: {', '.join(must) or '없음'}\n"
        f"{_settings_text(account, n_images)}\n{_diary_context(account)}{context}\n"
        "[고칠 점 — 모두 해결]\n" + "\n".join(f"- {i}" for i in issues) +
        f"\n\n[조사 메모 — 새 사실은 여기서만]\n{notes or '없음'}\n\n"
        f"[지금 글]\n{json.dumps(post, ensure_ascii=False)}\n\n"
        f"좋은 부분은 살리고 고칠 점만 해결한 전체 글을 같은 형식으로 다시 주세요.\n"
        f"{diary.FORMAT if diary.is_diary(account) else FORMAT}")
    post = _normalize(gemini.generate_json(prompt, system=system_prompt(account), temperature=0.5), keyword)
    return _diary_marks(post, account)


def earlier_texts(aid, limit=40):
    """Body texts of recent posts from both accounts (to avoid near-copies)."""
    texts = []
    for a in config.ACCOUNTS:
        for h in config.load_history(a)[-limit:]:
            path = h.get("json")
            try:
                texts.append(seo.body_text(json.loads(open(path, encoding="utf-8").read())["post"]))
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return texts


def image_count(account):
    value = account.get("IMAGE_COUNT", config.AUTO)
    return int(value) if value in ("4", "5", "6") else None


def generate(aid, account, keyword=None):
    """Keyword -> related searches -> research -> post -> SEO gate (rewrite until it passes).
    Returns {"keyword", "related", "notes", "post", "seo"}."""
    keyword = keyword or next_keyword(aid, account)
    rel = keywords.related(keyword)
    ranked = rel["ranked"]
    print(f"🔎 연관검색어 — 네이버 {len(rel['naver'])}개, 구글 {len(rel['google'])}개")
    if ranked:
        print("   " + ", ".join(ranked[:12]))
    else:
        print("   (네이버·구글에 연결하지 못해 AI가 연관검색어를 직접 정합니다)")
    must = keywords.best(keyword, ranked, 6)
    extra = [x for x in ranked if x not in must][:8]
    if must:
        print("   꼭 넣을 말: " + ", ".join(must))
    points = briefing.points(keyword)
    print("🧩 AI 브리핑·상위 글 공통 항목: " + (", ".join(briefing.labels(points)) or "가져오지 못함 → AI가 직접 구성"))
    cands = links.candidates(aid, keyword, account.get("TOPIC"))
    if links.enabled(account):
        print(f"🔗 내 블로그 관련 글 {len(cands)}개" + (": " + ", ".join(c["title"][:20] for c in cands[:3]) if cands else ""))
    context = briefing.prompt(points) + links.prompt(cands)
    print("📚 최신 정보 조사 중 (구글 검색 + 뉴스)...")
    notes = research(keyword, ranked)
    n_images = image_count(account) or 5
    print("✍ 글 쓰는 중...")
    post = write(keyword, must, extra, notes, account, n_images, context)
    must = must or post["related_used"][:6]
    length = account.get("LENGTH", config.AUTO)
    result = seo.analyze(post, keyword, must, length, notes=notes)
    print(seo.report(result))
    earlier = earlier_texts(aid)
    best = (result["score"], post, result)
    for attempt in range(MAX_REVISIONS):
        copy = max((seo.similarity(seo.body_text(post), t) for t in earlier), default=0)
        issues = list(result["issues"])
        if copy > COPY_LIMIT:
            issues.append(f"예전 글과 {copy:.0%} 겹칩니다. 같은 사실이라도 각도, 소제목, 문장을 완전히 새로 쓰세요.")
        if result["score"] >= GOOD_SCORE and copy <= COPY_LIMIT:
            break
        print(f"🔧 SEO 보완 ({attempt + 1}/{MAX_REVISIONS}): " + " / ".join(i[:40] for i in issues))
        post = revise(post, keyword, must, notes, account, n_images, issues, context)
        result = seo.analyze(post, keyword, must, length, notes=notes)
        print(seo.report(result))
        if result["score"] >= best[0]:
            best = (result["score"], post, result)
    _, post, result = best
    return {"keyword": keyword, "related": rel, "must": must, "notes": notes, "post": post, "seo": result,
            "briefing": points, "link_candidates": cands}


def _name_parts(text):
    """Two-letter pieces of every word ("건강검진" -> 건강, 강검, 검진): close names share some."""
    parts = set()
    for word in re.findall(r"[가-힣A-Za-z0-9]{2,}", text or ""):
        parts |= {word[i:i + 2] for i in range(len(word) - 1)}
    return parts


def pick_category(names, post, keyword, preferred=""):
    """The blog category to post in. The set name if the blog has it (exact, then contained, then the most shared
    words), else the AI's best fit among the blog's own categories, else the most shared words with the post.
    Returns (name, how)."""
    names = [n for n in names if n]
    if not names:
        return None, ""
    if preferred:
        sq = keywords.squash(preferred)
        exact = [n for n in names if keywords.squash(n) == sq]
        loose = [n for n in names if sq in keywords.squash(n) or keywords.squash(n) in sq]
        if exact or loose:
            return (exact or loose)[0], "설정한 카테고리"
        parts = _name_parts(preferred)
        scored = sorted(names, key=lambda n: -len(parts & _name_parts(n)))
        if parts & _name_parts(scored[0]):
            return scored[0], f"'{preferred}'과 가장 비슷한 카테고리"
    if len(names) == 1:
        return names[0], "카테고리가 하나뿐"
    try:
        answer = gemini.generate_json(
            f"네이버 블로그 글을 어느 카테고리에 올릴지 골라 주세요.\n글 제목: {post['title']}\n키워드: {keyword}\n"
            f"원하는 분야: {preferred or '없음'}\n카테고리 목록: {json.dumps(names, ensure_ascii=False)}\n"
            "글 내용과 가장 잘 맞는 것 (전체보기·공지 같은 것은 피함). 목록에 있는 이름 그대로 하나만.\n"
            'JSON으로만: {"category": "..."}', temperature=0.2)
        choice = str(answer.get("category", "")).strip() if isinstance(answer, dict) else ""
        if choice in names:
            return choice, "AI가 고름"
    except gemini.GeminiError:
        pass
    words = _name_parts(post["title"] + " " + keyword + " " + (preferred or ""))
    scored = sorted(names, key=lambda n: -len(words & _name_parts(n)))
    return scored[0], "제목과 가장 비슷한 카테고리"
