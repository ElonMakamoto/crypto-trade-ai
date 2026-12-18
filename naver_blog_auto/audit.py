"""Blog SEO editor rules (skills/blog-seo-editor/SKILL.md) for every post, plus the self-audit (PASS / FLAG).

The rules go to Gemini with the format skill of each mode. After writing, the same rules are checked in code:
- scrub() removes any [VERIFY] / [IMAGE] / [INTERNAL LINK] placeholder the AI still wrote (posts go out unedited)
- checks() adds weighted checks to the SEO / story gates, so a rewrite fixes them
- self_audit() is the PASS / FLAG list shown in the log and the preview
"""
import re
from datetime import datetime

import config
import keywords
import seo

EDITOR_SKILL = config.BASE_DIR / "skills" / "blog-seo-editor" / "SKILL.md"

PLACEHOLDER_RE = re.compile(
    r"\[\s*(?:VERIFY|IMAGE|INTERNAL\s*LINK|CLUSTER\s*LINK|NAVER\s*INTERNAL\s*LINK|LINK|확인\s*필요|이미지|사진|내부\s*링크)"
    r"[^\]]*\]", re.I)
URL_RE = re.compile(r"https?://\S+|www\.\S+")
# generic AI openings (the SEO gate's BANNED list covers the rest)
THROAT = [r"바쁜 현대", r"현대 사회", r"디지털 시대", r"찾고 계신가요", r"고민이신가요", r"시작해 볼까요", r"함께 알아",
          r"지금부터 .{0,10}알려", r"궁금하셨죠"]
# English / SEO jargon that must not show in a Naver post body
JARGON = [r"\bSEO\b", r"\bCTA\b", r"키워드", r"검색\s?의도", r"메타\s?설명", r"롱테일", r"백링크", r"상위\s?노출", r"클러스터"]


def editor_rules():
    try:
        return re.sub(r"^---.*?---\s*", "", EDITOR_SKILL.read_text(encoding="utf-8"), flags=re.S)
    except OSError:
        return ""


def with_rules(system):
    rules = editor_rules()
    return f"{system}\n\n{rules}" if rules else system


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
    return out


def self_audit(post, keyword, result, notes=None, mode="seo"):
    """-> [(PASS|FLAG, item, detail)] following the editor's checklist."""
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
    row(not leaks, "링크·자리표시 정리 (외부·내부 링크 없음)", ", ".join(leaks[:3]) or "깔끔")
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
    return rows


def report(rows):
    flags = sum(1 for r in rows if r[0] == "FLAG")
    lines = [f"🧾 자체 점검: PASS {len(rows) - flags} / FLAG {flags}"]
    lines += [f"  {'✅ PASS' if s == 'PASS' else '🚩 FLAG'} {item}: {detail}" for s, item, detail in rows]
    return "\n".join(lines)
