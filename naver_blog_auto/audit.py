"""Editor rules for every post, plus the self-audit (PASS / FLAG):
- skills/blog-seo-editor/SKILL.md: the senior blog writer + SEO editor rules
- skills/naver-briefing-editor/SKILL.md: the 2027 Naver search rules (AI 브리핑 인용, 홈판 노출, 체류시간)

The rules go to Gemini with the format skill of each mode. After writing, the same rules are checked in code:
- scrub() removes any [VERIFY] / [IMAGE] / [INTERNAL LINK] placeholder the AI still wrote (posts go out unedited)
- drop_greeting() takes "안녕하세요" / weather small talk off the opening (the first sentence must carry value)
- settle_title() keeps the AI's pick of its 3 title candidates unless another one fits the rules better
- checks() adds advisory checks to the SEO / story gates, so a rewrite fixes them
- self_audit() is the PASS / FLAG list shown in the log and the preview
"""
import re
from datetime import datetime

import config
import keywords
import seo

EDITOR_SKILL = config.BASE_DIR / "skills" / "blog-seo-editor" / "SKILL.md"
BRIEFING_SKILL = config.BASE_DIR / "skills" / "naver-briefing-editor" / "SKILL.md"

PLACEHOLDER_RE = re.compile(
    r"\[\s*(?:VERIFY|IMAGE|INTERNAL\s*LINK|CLUSTER\s*LINK|NAVER\s*INTERNAL\s*LINK|LINK|확인\s*필요|이미지|사진|내부\s*링크)"
    r"[^\]]*\]", re.I)
URL_RE = re.compile(r"https?://\S+|www\.\S+")
# generic AI openings (the SEO gate's BANNED list covers the rest)
THROAT = [r"바쁜 현대", r"현대 사회", r"디지털 시대", r"찾고 계신가요", r"고민이신가요", r"시작해 볼까요", r"함께 알아",
          r"지금부터 .{0,10}알려", r"궁금하셨죠"]
# English / SEO jargon that must not show in a Naver post body
JARGON = [r"\bSEO\b", r"\bCTA\b", r"키워드", r"검색\s?의도", r"메타\s?설명", r"롱테일", r"백링크", r"상위\s?노출", r"클러스터"]


def _skill(path):
    try:
        return re.sub(r"^---.*?---\s*", "", path.read_text(encoding="utf-8"), flags=re.S)
    except OSError:
        return ""


def editor_rules():
    return _skill(EDITOR_SKILL)


def briefing_rules():
    return _skill(BRIEFING_SKILL)


def with_rules(system):
    """The mode's format skill + the editor rules + the 2027 Naver search rules (they win where they overlap)."""
    return "\n\n".join(p for p in (system, editor_rules(), briefing_rules()) if p)


# ---------------------------------------------------------------- 2027 rules: opening, title, subtitles
HELLO_RE = re.compile(r"^\s*(?:(?:여러분|이웃님들?)\s*,?\s*)?(?:안녕하세요|안녕하십니까|반갑습니다)"
                      r"(?:\s*,?\s*(?:여러분|이웃님들?))?\s*[,.!~?]*\s*")
SMALLTALK_RE = re.compile(r"^\s*(?:(?:오늘|요즘|이번\s*주|어제)\s*(?:은|도|따라|부터)?\s*날씨|날씨가\s|"
                          r"좋은\s*(?:아침|하루|저녁)|즐거운\s*(?:주말|하루|한\s*주)|행복한\s*(?:주말|하루)|"
                          r"오랜만에\s*(?:인사|포스팅|글을))")
# a sentence ends at . ! ? or ~ followed by a space or the end ("19~34세", "4.5%" stay whole)
SENTENCE_RE = re.compile(r".+?(?:[.!?]+|~+)[\"”’']*(?=\s|$)|.+$")


def _strip_hello(sentence, keyword=""):
    """A sentence without its greeting: "" (drop it all), or what is left after "안녕하세요, "."""
    s = sentence.strip()
    plain = seo.clean(s)
    if SMALLTALK_RE.match(plain) and not ("날씨" in (keyword or "") and "날씨" in plain):
        return ""
    m = HELLO_RE.match(s)
    if not m:
        return s
    rest = s[m.end():].strip()
    return "" if len(rest) < 4 else rest  # "저는 10년차 간호사예요" after the greeting stays: that's the proof


def drop_greeting(paragraphs, keyword=""):
    """Greeting / small-talk sentences off the start of the opening. -> (paragraphs, removed sentences)."""
    paras, removed = [p for p in paragraphs or []], []
    while paras:
        lines = paras[0].split("\n")
        while lines:
            sentences = [m.group(0).strip() for m in SENTENCE_RE.finditer(lines[0]) if m.group(0).strip()]
            if not sentences:
                lines.pop(0)
                continue
            first = _strip_hello(sentences[0], keyword)
            if first == sentences[0]:
                break  # the first real sentence
            removed.append(sentences[0])
            rest = " ".join(([first] if first else []) + sentences[1:]).strip()
            if rest:
                lines[0] = rest
                if first:
                    break
            else:
                lines.pop(0)
        if lines:
            paras[0] = "\n".join(lines)
            break
        paras.pop(0)
    return paras, removed


def opens_with_greeting(post, keyword=""):
    return bool(drop_greeting(post.get("intro", [])[:1], keyword)[1])


TITLE_TYPES = ["홈판형", "정보형", "후킹형"]
LIST_RE = re.compile(r"\d+\s*(?:가지|개|명|단계|곳|커플|순간|장면|포인트|번|위|선)|TOP\s?\d+|베스트\s?\d+", re.I)
QUESTION_HEAD_RE = re.compile(r"[?？]\s*$|(?:까|나요|ㄹ까|을까|일까|할까|뭘까|는지|은지)\s*$|^(?:왜|어떻게|얼마|언제|누가|무엇|어디|뭐가)")
SUMMARY_HEAD_RE = re.compile(r"\d|가지|핵심|기준|정리|이유|결국|방법|조건|비용|순서|차이|주의|포인트|한눈에|요약|결론|"
                             r"선택|결과|전부|총정리|체크|비결|원칙")


def title_candidates(value):
    """The AI's title_candidates -> [{"type", "title"}] (plain strings are fine too)."""
    out = []
    for i, item in enumerate(value if isinstance(value, list) else []):
        if isinstance(item, dict):
            kind, title = str(item.get("type") or "").strip(), item.get("title") or ""
        else:
            kind, title = "", item
        title = re.sub(r"\s+", " ", seo.clean(str(title))).strip()
        if title:
            out.append({"type": kind or TITLE_TYPES[min(i, 2)], "title": title})
    return out[:3]


def keyword_hits(title, keyword):
    """How often the keyword is in the title (all of its words, not side by side, count as once)."""
    full = seo.count(title, keyword)
    if full:
        return full
    words = [w for w in (keyword or "").split() if len(w) >= 2]
    return 1 if words and all(seo.count(title, w) for w in words) else 0


def keyword_repeated(title, keyword):
    words = [w for w in (keyword or "").split() if len(w) >= 2]
    return seo.count(title, keyword) >= 2 or bool(words and seo.count(title, words[0]) >= 2)


def settle_title(post, keyword, lo, hi, front=False, form=None):
    """The final title among the AI's pick and its candidates: length lo..hi, the keyword once (near the front when
    front=True), and the mode's title form. The AI's own pick wins a tie."""
    pool = [post.get("title") or ""] + [c["title"] for c in post.get("title_candidates") or []]
    pool = [t for t in dict.fromkeys(pool) if t]
    if not pool:
        return ""

    def grade(t):
        pos = keywords.squash(t).find(keywords.squash(keyword))
        return ((lo <= len(t) <= hi) + (keyword_hits(t, keyword) >= 1 and not keyword_repeated(t, keyword))
                + (not front or 0 <= pos <= 12) + (form is None or bool(form(t))))

    return max(pool, key=grade)


def headline_style(heading):
    plain = seo.clean(heading)
    return "question" if QUESTION_HEAD_RE.search(plain) else "summary" if SUMMARY_HEAD_RE.search(plain) else ""


def scrub(value):
    """Placeholders out of every string of the post (lists and dicts too)."""
    if isinstance(value, str):
        return re.sub(r"[ \t]{2,}", " ", PLACEHOLDER_RE.sub("", value)).strip()
    if isinstance(value, list):
        return [x for x in (scrub(v) for v in value) if x != ""]
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()}
    return value


def _found(patterns, text):
    return sorted({m.group(0) for p in patterns for m in re.finditer(p, text)})


def unverified_numbers(text, notes):
    """Numbers in the post that the research notes don't have (likely made up). Small counts and years are fine."""
    if not notes:
        return []
    pool = re.sub(r"[,\s]", "", notes)
    year = datetime.now().year
    out = []
    for m in re.finditer(r"\d[\d,.]*\d|\d", text):
        n = m.group(0).replace(",", "").rstrip(".")
        try:
            value = float(n)
        except ValueError:
            continue
        if value < 10 or (value.is_integer() and abs(value - year) <= 1):
            continue
        if n not in pool:
            out.append(m.group(0))
    return list(dict.fromkeys(out))


def _text(post):
    return seo.clean(post.get("title")) + "\n" + seo.body_text(post)


def checks(post, keyword, notes=None):
    """Checks for the gates (same shape as seo.analyze checks). Weight 0 on purpose: a failed one makes the AI
    rewrite the post, but it does not lower the score. (With weight they pushed posts under the 75-point
    저품질 gate, and those posts were saved as drafts instead of being published.)"""
    text = _text(post)
    raw = str(post)
    quick = seo.clean(post.get("quick_take", ""))
    out = []

    def add(ok, weight, name, detail, fix):
        out.append({"ok": bool(ok), "weight": weight, "name": name, "detail": detail, "fix": fix})

    add(30 <= len(quick) <= 220, 0, "한줄 요약 (도입부 바로 뒤)", f"{len(quick)}자",
        "quick_take에 그것만 읽어도 핵심 답이 되는 2~3문장 요약을 쓰세요 (40~200자).")
    throat = _found(THROAT, text)
    jargon = _found(JARGON, seo.body_text(post))
    add(not throat and not jargon, 0, "AI 상투어·영어 SEO 용어 없음", ", ".join(throat + jargon) or "없음",
        f"다음 표현을 빼고 구체적인 문장으로 바꾸세요: {', '.join(throat + jargon)}")
    leaks = PLACEHOLDER_RE.findall(raw) + URL_RE.findall(text)
    add(not leaks, 0, "자리표시·링크 없음", ", ".join(leaks[:3]) or "없음",
        "[VERIFY]·[IMAGE]·[LINK] 같은 자리표시와 주소를 본문에서 모두 빼세요.")
    if notes is not None:
        made_up = unverified_numbers(text, notes)
        add(len(made_up) <= 1, 0, "조사 메모에 있는 숫자만", ", ".join(made_up[:6]) or "모두 확인됨",
            f"조사 메모에 없는 숫자({', '.join(made_up[:6])})는 빼거나 메모에 있는 숫자로 바꾸세요. 지어내지 마세요.")
    # the 2027 Naver search rules (skills/naver-briefing-editor)
    title = seo.clean(post.get("title"))
    cands = post.get("title_candidates") or []
    add(len(cands) >= 3, 0, "제목 후보 3개 → 1개 확정", " / ".join(c["title"] for c in cands) or "후보 없음",
        "title_candidates에 홈판형(숫자·리스트)·정보형·후킹형 제목을 하나씩 쓰고, 클릭률이 가장 높을 것을 title로 쓰세요.")
    add(keyword_hits(title, keyword) >= 1 and not keyword_repeated(title, keyword), 0, "제목에 키워드 1번 (반복 없음)",
        title, f"제목에 '{keyword}'를 자연스럽게 딱 1번만 넣으세요 (두 번 이상 반복 금지).")
    add(not opens_with_greeting(post, keyword), 0, "첫 문장: 인사·잡담 없이 가치부터",
        seo.clean((post.get("intro") or [""])[0]).split("\n")[0][:50],
        "첫 1~2문장에 인사·날씨·잡담 없이 작성자 실적이나 이 글의 핵심 이득을 바로 쓰세요.")
    heads = [s.get("heading", "") for s in post.get("sections", [])]
    styled = sum(1 for h in heads if headline_style(h))
    if post.get("mode") == "diary":
        import diary

        out += diary.checks(post)  # a diary has scenes as subtitles, not questions
    else:
        add(heads and styled * 2 >= len(heads), 0, "소제목: 질문형·핵심 요약형", f"{styled}/{len(heads)}개",
            "소제목을 질문형('~는 얼마일까?')이나 핵심 요약형('~는 3가지가 핵심')으로 바꾸고, 첫 문단은 결론부터 쓰세요.")
    summary = [seo.clean(x) for x in post.get("summary") or [] if seo.clean(x)]
    add(1 <= len(summary) <= 3 and all(len(x) <= 80 for x in summary), 0, "핵심 3줄 요약 (글 끝)", f"{len(summary)}줄",
        "summary에 본문 핵심을 3줄 이내로 요약하세요 (한 줄 40자 안팎, 조사 메모의 사실만).")
    share = seo.clean(post.get("share_line", ""))
    add(5 <= len(share) <= 100, 0, "외부 유입용 공유 멘트", share[:40] or "없음",
        "share_line에 인스타그램 등에서 이 글로 들어오게 할 짧은 공유 멘트 한 줄을 쓰세요 (주소 없이).")
    return out


def self_audit(post, keyword, result, notes=None, mode="seo", links=None, links_off=False):
    """-> [(PASS|FLAG, item, detail)] following the editor's checklist and the 2027 Naver search rules.
    links: the internal links that go into the post (None = not decided)."""
    title = seo.clean(post.get("title"))
    body = seo.body_text(post)
    intro = " ".join(seo.clean(p) for p in post.get("intro", []))
    quick = seo.clean(post.get("quick_take", ""))
    pos = keywords.squash(title).find(keywords.squash(keyword))
    rows = []

    def row(ok, item, detail):
        rows.append(("PASS" if ok else "FLAG", item, detail))

    row(0 <= pos <= 12 and len(title) <= 45, "제목: 핵심어 앞쪽·길이", f"{title} ({len(title)}자)")
    row(len(post.get("intro", [])) >= 2 and 30 <= len(quick) <= 220, "도입 훅 + 한줄 요약", quick[:60] or "요약 없음")
    intent = post.get("search_intent") or ("이슈형" if mode == "story" else "")
    row(bool(intent) and seo.count(intro + quick, keyword) > 0, "검색 의도에 맞는 답", f"{intent or '?'}")
    leaks = PLACEHOLDER_RE.findall(str(post)) + URL_RE.findall(body)
    row(not leaks, "자리표시·주소 없음 (본문 글자 안)", ", ".join(leaks[:3]) or "깔끔")
    if mode == "story":
        lines = [x for p in post.get("intro", []) + [q for s in post.get("sections", []) for q in s.get("paragraphs", [])]
                 for x in p.split("\n") if x.strip()]
        long = [x for x in lines if len(x) > 45]
        row(len(long) <= max(2, len(lines) // 10), "읽기 쉬움 (짧은 줄)", f"긴 줄 {len(long)}개")
    else:
        paras = seo.paragraphs(post)
        long = [p for p in paras if len(re.findall(r"[.!?]", p)) > 3 or len(p) > 230]
        row(len(long) <= 1, "읽기 쉬움 (문단 1~3문장)", f"긴 문단 {len(long)}개")
    fluff = _found(THROAT + seo.BANNED, title + "\n" + body) + _found(JARGON, body)
    made_up = unverified_numbers(title + "\n" + body, notes) if notes is not None else []
    row(not fluff and len(made_up) <= 1, "군더더기·지어낸 내용 없음",
        ", ".join(fluff + [f"메모에 없는 숫자 {x}" for x in made_up[:4]]) or "없음")
    row(result.get("score", 0) >= 75, "품질 점수", f"{result.get('score', 0)}/100")
    # 2027 Naver search rules
    cands = post.get("title_candidates") or []
    row(len(cands) >= 3, "제목 후보 3개 → 최종 1개",
        " / ".join(f"{c['type']}: {c['title']}" for c in cands) or "후보 없음")
    first = seo.clean((post.get("intro") or [""])[0]).split("\n")[0]
    row(not opens_with_greeting(post, keyword), "첫 문장 가치 입증 (인사·잡담 없음)", first[:50] or "-")
    heads = [s.get("heading", "") for s in post.get("sections", [])]
    styled = sum(1 for h in heads if headline_style(h))
    summary = [x for x in post.get("summary") or [] if x]
    if mode == "diary":
        import diary

        bad = [c["name"] for c in diary.checks(post) if not c["ok"]]
        row(not bad and 1 <= len(summary) <= 3, "일기체 (1인칭·지어낸 경험 없음 + 3줄 메모)", " / ".join(bad) or "좋아요")
    else:
        row(heads and styled * 2 >= len(heads) and 1 <= len(summary) <= 3,
            "AI 브리핑 인용형 (질문·요약형 소제목 + 3줄 요약)", f"소제목 {styled}/{len(heads)}개 · 요약 {len(summary)}줄")
    if links_off:
        row(True, "내부 링크 (내 블로그 관련 글)", "꺼 둠 (⚙ 글 설정 → 내 글 링크)")
    elif links:
        row(len(links) >= 2, "내부 링크 (내 블로그 관련 글)", " / ".join(f"{x['title'][:24]}" for x in links))
    elif links is not None:
        import links as links_mod

        row(False, "내부 링크 (내 블로그 관련 글)", links_mod.placeholder(post) + " — 관련 글이 아직 없어 본문엔 넣지 않음")
    tags = post.get("tags") or []
    share = seo.clean(post.get("share_line", ""))
    row(5 <= len(tags) <= 7 and bool(share), "해시태그 5~7개 · 외부 공유 멘트", f"태그 {len(tags)}개 · {share[:30] or '멘트 없음'}")
    return rows


def plan_lines(post, links=None, points=None, links_off=False):
    """The 2027 output for the log: title candidates, common items, internal links, hashtags and the share line."""
    lines = []
    cands = post.get("title_candidates") or []
    if cands:
        lines.append("🏷 제목 후보 — " + " / ".join(f"{c['type']}: {c['title']}" for c in cands))
    lines.append(f"   ✔ 최종 제목: {post.get('title', '')}")
    if post.get("greeting_removed"):
        lines.append("✂ 첫 문장의 인사·잡담을 지웠어요: " + " / ".join(post["greeting_removed"][:3]))
    if points is not None:
        found = ", ".join(label for label, _, _ in points) or "가져오지 못함 → AI가 직접 구성"
        lines.append(f"🧩 AI 브리핑·상위 글 공통 항목: {found}")
    if links_off:
        lines.append("🔗 내부 링크: 꺼 둠")
    elif links:
        lines.append("🔗 내부 링크 (본문 중간·아래): " + " / ".join(f"'{x['title'][:30]}'" for x in links))
    elif links is not None:
        import links as links_mod

        lines.append(f"🔗 내부 링크: 관련 글이 아직 없어요 → {links_mod.placeholder(post)}")
    lines.append("#️⃣ 해시태그: " + " ".join(f"#{t}" for t in post.get("tags") or []))
    if post.get("share_line"):
        lines.append(f"📣 외부 유입용 한 줄 멘트: {post['share_line']}")
    return lines


def report(rows):
    flags = sum(1 for r in rows if r[0] == "FLAG")
    lines = [f"🧾 자체 점검: PASS {len(rows) - flags} / FLAG {flags}"]
    lines += [f"  {'✅ PASS' if s == 'PASS' else '🚩 FLAG'} {item}: {detail}" for s, item, detail in rows]
    return "\n".join(lines)
