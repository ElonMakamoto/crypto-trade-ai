"""Diary mode (일기형): a first-person diary entry that still answers the search (skills/naver-diary/SKILL.md).

It uses the SEO writer's pipeline (related searches, research, rewrite loop, 2027 rules) with its own voice, answer
format, checks and layout (render.diary_blocks). Things the writer did or bought come only from the account's memo.
"""
import re
from datetime import datetime

import audit
import config
import seo
import timeslots

SKILL = config.BASE_DIR / "skills" / "naver-diary" / "SKILL.md"
WEEKDAYS = "월화수목금토일"


def is_diary(account):
    return account.get("FORMAT") == "diary"


def rules():
    return audit._skill(SKILL)


def date_line(now=None):
    now = now or datetime.now(timeslots.KST)
    return f"📔 {now.year}년 {now.month}월 {now.day}일 {WEEKDAYS[now.weekday()]}요일"


FORMAT = """JSON으로만 답하세요. 형식:
{
 "search_intent": "정보형|방법형|비교형|구매형|이슈형 중 하나",
 "angle": "오늘 일기의 핵심 답 한 문장",
 "title_candidates": [{"type": "홈판형", "title": "메인 키워드 + 숫자·리스트 (오늘 알게 된 N가지)"},
                      {"type": "정보형", "title": "메인 키워드 + 무엇을 찾아본 기록인지"},
                      {"type": "후킹형", "title": "메인 키워드 + 오늘의 생각·반전"}],
 "title": "위 후보 중 클릭률이 가장 높을 제목 그대로 (메인 키워드로 시작, 딱 1번)",
 "intro": ["첫 문단: 메인 키워드가 들어간 오늘의 계기 + 알게 된 핵심 답 (인사·날씨 금지)", "왜 마음에 걸렸는지", "그래서 무엇을 찾아봤는지"],
 "quick_take": "오늘의 한 줄: 그것만 읽어도 답이 되는 2문장 (40~200자)",
 "primary_keyword": "핵심 검색어", "secondary_keywords": ["보조 검색어 3~8개"],
 "sections": [
   {"heading": "일기의 한 장면 같은 소제목 (30자 이내, 2개 이상에 키워드·연관검색어)",
    "paragraphs": ["2~3문장: 일기 말투로, 알게 된 사실을 생각과 함께", "문단", "문단"], "bullets": ["메모 목록 (글 전체에서 한 섹션만, 나머지는 빈 배열)"],
    "image": {"query_en": "2-4 English words for a REAL photo of what this part is about", "query_ko": "같은 뜻의 한국어 사진 검색어",
              "points": ["카드 문구 1 (본문에 쓴 핵심만)", "카드 문구 2"], "caption": "사진 아래 짧은 설명 (내가 찍은 것처럼 쓰지 않기)"}}
 ],
 "summary": ["오늘의 3줄 메모 1 (40자 안팎, 사실만)", "2", "3"],
 "outro": ["하루를 닫는 1~2문장 + 댓글로 이어질 혼잣말 한 문장"],
 "tags": ["추천 해시태그 5~7개, 띄어쓰기·# 없이"],
 "internal_links": [{"no": 1, "reason": "[내 블로그의 관련 글] 번호와, 그 글을 눌러 볼 구체적인 이유 한 문장 (없으면 빈 배열)"}],
 "link_topics": ["관련 글이 없을 때만: 다음에 쓰면 이 글과 이어질 주제 2개"],
 "share_line": "인스타그램 등에서 이 글로 들어오게 하는 짧은 공유 멘트 한 줄 (50자 안팎, 주소 없이)",
 "related_used": ["본문에 실제로 넣은 연관검색어들"],
 "photo_kind": "news(실제 인물·방송·사건·제도·신제품이 주인공) 또는 daily(음식·살림·여행·건강 같은 생활 소재)",
 "photos": {"top": "2-4 English words for a photo of the MAIN subject itself", "middle": "", "end": "2-4 English words for a calm closing photo about the subject"},
 "thumbnail_title": "대표 이미지에 크게 넣을 제목 (16자 이내, 줄바꿈할 곳에 /)",
 "image_style": "minimal|pastel|memo|magazine 중 글에 어울리는 것"
}
문단 안에서 강조할 단어는 **굵게** 표시하세요 (문단당 1번 이하)."""

VOICE = ("일기체: 혼자 적어 두는 말투. '~했다', '~더라', '~네', '~인 것 같다', '~해야지'를 섞고, 가끔 짧은 혼잣말. "
         "존댓말·강의 말투·기사체는 쓰지 않음")
STYLE = "일기: 오늘의 계기 → 찾아보며 알게 된 것 → 의외였던 점 → 바뀐 생각 → 하루 마무리"

SELF = re.compile(r"오늘|어제|아침|점심|저녁|밤에|나는|나도|내가|내 |저는|저도|제가|문득|싶었|싶다|생각|궁금|느꼈|마음")
LECTURE = re.compile(r"여러분|알려\s?드릴|정리해\s?드|추천\s?드|소개해\s?드|말씀드|안내해\s?드")
# doing/buying/visiting something in person: only fine when the account's memo has real experiences
LIVED = re.compile(r"직접\s?(?:사|써|먹|가|다녀|만들|발라|해)\s?[가-힣]*|내돈내산|(?:다녀왔|사\s?왔|사\s?먹었|먹어\s?봤|써\s?봤|발라\s?봤|주문했|"
                   r"구매했|결제했)[가-힣]*|(?:남편|아내|엄마|아빠|딸|아들|친구|동료|이웃)(?:이|가|은|는|한테|랑|와|과)\s")


def checks(post):
    """Diary checks. Weight 0: a failed one goes into the rewrite but never turns the post into a draft (only the
    '위험 단어' one is read by main.quality_gate, as in the news-story format)."""
    import story

    title, body = seo.clean(post.get("title")), seo.body_text(post)
    paras = [seo.clean(p) for p in post.get("intro", [])
             + [x for s in post.get("sections", []) for x in s.get("paragraphs", [])]]
    voiced = sum(1 for p in paras if SELF.search(p))
    lecture = sorted({m.group(0) for m in LECTURE.finditer(body)})
    lived = [] if post.get("has_memo") else list(dict.fromkeys(m.group(0).strip() for m in LIVED.finditer(body)))
    risky = sorted({m.group(0) for p in story.RISKY for m in re.finditer(p, title + "\n" + body)})
    listed = sum(1 for s in post.get("sections", []) if s.get("bullets"))
    out = []

    def add(ok, name, detail, fix):
        out.append({"ok": bool(ok), "weight": 0, "name": name, "detail": detail, "fix": fix})

    add(paras and voiced * 3 >= len(paras) and not lecture, "일기 말투 (1인칭, 안내 말투 없음)",
        f"{voiced}/{len(paras)}문단" + (f" · {', '.join(lecture[:3])}" if lecture else ""),
        "설명문이 아니라 일기로 고치세요: 오늘의 계기와 내 생각을 문단마다 넣고, '여러분'·'알려 드릴게요' 같은 말투를 빼세요.")
    add(not lived, "지어낸 경험 없음 (내 메모에 있는 것만)", ", ".join(lived[:4]) or "없음",
        f"[내 메모]에 없는 경험({', '.join(lived[:4])})을 빼고, 찾아보고 읽고 생각한 이야기로 바꾸세요.")
    add(listed <= 1, "목록은 한 군데만", f"{listed}곳", "목록(bullets)은 한 섹션에만 두고 나머지는 문장으로 풀어 쓰세요.")
    add(not risky, "저품질 위험 단어 없음 (광고·도박·의료 과장)", ", ".join(risky) or "없음",
        f"다음 단어는 네이버 저품질·광고 판정 위험이 있어요. 빼거나 다른 말로 바꾸세요: {', '.join(risky)}")
    return out
