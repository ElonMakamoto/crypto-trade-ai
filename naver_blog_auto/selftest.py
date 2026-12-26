"""Self-test used by the Windows build (and by developers): everything except the real Naver/Google calls.

It draws every image style, runs the SEO gate on a sample post, builds the editor blocks and preview, checks
the search-result parsers, and drives a stand-in SmartEditor (tests/mock_editor.html) in the real browser:
title, text, 4+ photos in the right order, tags and the publish button.
"""
import random
import sys
import tempfile
import traceback
from pathlib import Path

SAMPLE = {
    "title": "청년도약계좌 조건 2026 신청 방법과 금리 한 번에 정리",
    "intro": ["**청년도약계좌 조건**은 나이 19~34세, 개인소득과 가구소득 기준을 함께 봐요. 청년도약계좌 신청은 "
              "은행 앱에서 매달 열리는 신청 기간에 할 수 있어요.",
              "아래에서 조건, 신청 방법, 금리, 중도해지까지 순서대로 정리했어요."],
    "sections": [
        {"heading": "청년도약계좌 조건은?", "paragraphs": ["나이와 소득 기준을 모두 맞춰야 해요. 병역 기간은 나이에서 빼 줘요.",
                                                    "청년도약계좌 조건 중 소득은 직전 과세기간 기준이에요."],
         "bullets": ["나이 19~34세", "개인소득 기준 충족", "가구소득 중위 250% 이하"],
         "image": {"query_en": "young korean saving money", "points": ["나이 19~34세", "소득 기준 확인"], "caption": "청년도약계좌 조건 요약"}},
        {"heading": "청년도약계좌 신청 방법", "paragraphs": ["은행 앱에서 가입 신청 후 심사를 기다리면 돼요.", "심사는 보통 2~3주 걸려요."],
         "bullets": [], "image": {"query_en": "bank app smartphone", "points": ["앱에서 신청", "심사 2~3주"], "caption": ""}},
        {"heading": "청년도약계좌 금리와 정부기여금", "paragraphs": ["기본금리에 우대금리가 더해져요.", "정부기여금은 소득 구간별로 달라요."],
         "bullets": [], "image": {"query_en": "interest rate chart", "points": [], "caption": ""}},
        {"heading": "청년도약계좌 중도해지 시 주의할 점", "paragraphs": ["특별중도해지 사유에 해당하면 혜택이 유지돼요."],
         "bullets": [], "image": {"query_en": "warning sign", "points": ["특별중도해지 확인"], "caption": ""}},
    ],
    "summary": ["나이 19~34세", "은행 앱에서 신청", "심사 2~3주", "중도해지 사유 확인"],
    "outro": ["청년도약계좌 조건을 먼저 확인하고 신청 기간에 맞춰 준비하세요."],
    "tags": ["청년도약계좌조건", "청년도약계좌", "청년도약계좌신청", "청년도약계좌금리", "청년적금", "정부지원금", "사회초년생"],
    "thumbnail_title": "청년도약계좌 조건/한 번에 정리",
}


def login_keep_test():
    """A QR login leaves only session cookies: they must survive closing the browser (saved copy put back)."""
    import naver

    aid = "selftest_login"
    naver.forget_cookies(aid)
    with naver.Session(aid, headless=True) as s:
        s.ctx.add_cookies([{"name": "NID_AUT", "value": "aut", "domain": ".naver.com", "path": "/"},
                           {"name": "NID_SES", "value": "ses", "domain": ".naver.com", "path": "/"}])
        assert s.has_login_cookie()
    with naver.Session(aid, headless=True) as s:  # a new browser: Chromium dropped the session cookies
        names = {c["name"]: c["value"] for c in s.ctx.cookies(["https://www.naver.com"])}
    assert names.get("NID_AUT") == "aut" and names.get("NID_SES") == "ses", names
    naver.forget_cookies(aid)
    with naver.Session(aid, headless=True) as s:
        assert not s.has_login_cookie()
    return "login kept after closing the browser (QR login)"


def browser_test(blocks, tmp):
    """Drive the stand-in editor with the same code that drives Naver's editor."""
    import config
    import naver

    mock = config.BASE_DIR / "tests" / "mock_editor.html"
    profile_aid = "selftest"
    with naver.Session(profile_aid, headless=True) as s:
        s.page.goto(mock.resolve().as_uri())
        editor = naver.Editor(s.page)
        editor.wait_ready(timeout=20)
        methods, n_images = naver.fill(editor, SAMPLE["title"], blocks)
        order = s.page.evaluate("""() => [...document.querySelectorAll('.se-content > .se-component')]
            .map(c => c.classList.contains('se-image') ? 'IMG' : c.innerText.trim().replace(/\\s+/g, ' '))
            .filter(Boolean)""")
        title = s.page.inner_text(".se-documentTitle")
        url = editor.publish(SAMPLE["tags"], lambda names: "재테크 정보" if "재테크 정보" in names else None)
        category = s.page.inner_text(".selectbox_button__mock")
        tags = s.page.evaluate("() => [...document.querySelectorAll('.tag')].map(t => t.textContent)")
    assert SAMPLE["title"][:10] in title, f"title missing: {title!r}"
    expected_images = sum(1 for b in blocks if b["type"] == "image")
    assert n_images == expected_images, f"images {n_images}/{expected_images}"
    assert order[0] == "IMG", f"the title card should come first: {order[:3]}"
    body = " ".join(order)
    for sec in SAMPLE["sections"]:
        assert sec["heading"][:8] in body, f"heading missing: {sec['heading']}"
    assert naver.log_no(url) == "223456789012", url
    assert len(tags) == 7, tags
    assert category == "재테크 정보", category
    return f"browser ok ({', '.join(sorted(methods))}; {n_images} images in order)"


STORY_RAW = {
    "keyword": "연애전쟁", "title": "이효리 \"제발 헤어져라\" 연애전쟁, 19커플 중 5커플 결국 이별한 이유",
    "opening_image": {"who": "이효리", "query": "연애전쟁"},
    "opening": [["\"제발 헤어져라\"", "<b>이효리</b>의 한마디였습니다."], ["그 커플은 어떤 선택을 했을까요."]],
    "sections": [{"heading": f"소제목 {i}", "images": [{"who": "서장훈", "query": "연애전쟁"}],
                  "chunks": [["짧은 줄 하나", "짧은 줄 둘"], ["다만 시즌2는 아직 공식 발표되지 않았습니다."]]}
                 for i in range(1, 5)],
    "question": "어떤 커플이 가장 기억에 남나요?", "tags": ["연애전쟁", "이효리", "서장훈", "JTBC", "연애예능"],
    "summary": ["19커플 중 5커플이 이별을 택했어요", "MC들의 조언이 선택을 갈랐어요", "시즌2는 아직 공식 발표 전이에요"],
    "share_line": "연애전쟁 19커플의 최종 선택, 3줄로 정리했어요 #연애전쟁",
}
STORY_LINKS = [{"url": "https://blog.naver.com/me/223000000001", "title": "연애전쟁 지난 회차 정리",
                "reason": "지난 회차에서 갈등이 시작된 장면은 이 글에 정리해 뒀어요.", "place": "middle"},
               {"url": "https://blog.naver.com/me/223000000002", "title": "연애전쟁 MC 반응 모음",
                "reason": "MC들이 한 말을 회차별로 보고 싶다면 이 글이 도움이 돼요.", "place": "bottom"}]


def story_browser_test(tmp):
    """The 연애 story layout in the stand-in editor: quotation subtitles, captions, 2 internal links in the body
    (middle and before the 3-line summary, never at the end), the summary, footer."""
    import config
    import naver
    import render
    import story

    post = story.normalize(STORY_RAW, "연애전쟁")
    pics = []
    for i, place in enumerate(["top"] + [("section", k) for k in range(4)]):
        path = tmp / f"story{i}.jpg"
        __import__("PIL.Image", fromlist=["Image"]).new("RGB", (800, 500), (180, 190, 200)).save(path)
        pics.append({"path": path, "caption": "이효리 / 출처: 톱스타뉴스", "place": place})
    blocks = render.story_blocks(post, pics, {"url": "https://blog.naver.com/me/223000000009", "title": "지난 글"},
                                 ["톱스타뉴스"], links=STORY_LINKS)
    with naver.Session("selftest", headless=True) as s:
        s.page.goto((config.BASE_DIR / "tests" / "mock_editor.html").resolve().as_uri())
        editor = naver.Editor(s.page)
        editor.wait_ready(timeout=20)
        methods, n_images = naver.fill(editor, post["title"], blocks)
        found = s.page.evaluate("""() => ({
            quotes: [...document.querySelectorAll('.se-quotation')].map(q => q.innerText.trim()),
            cards: document.querySelectorAll('.se-oglink').length,
            text: document.querySelector('.se-content').innerText})""")
        found_center = s.page.evaluate("""() => [...document.querySelectorAll('.se-content .se-text .se-text-paragraph')]
            .filter(p => p.innerText.trim()).every(p => getComputedStyle(p).textAlign === 'center')""")
    assert len(found["quotes"]) == 4 and "소제목 1" in found["quotes"][0], found["quotes"]
    assert found["cards"] == 2 and "함께보면" not in found["text"], "2 internal links, no [함께보면 좋은 글]"
    assert "223000000009" not in found["text"], "the old related_post argument is not used any more"
    for link in STORY_LINKS:
        assert link["reason"] in found["text"], link["reason"]
    text = found["text"]
    assert text.index(STORY_LINKS[1]["reason"]) < text.index("핵심 3줄 요약") < text.index("어떤 커플이"), \
        "the last link sits above the 3-line summary and the reader question"
    assert "<b>" not in found["text"] and "</b>" not in found["text"], "no raw HTML tags in the post"
    for must in ("이효리 / 출처: 톱스타뉴스", "무단 전재, 재배포 및 AI학습 이용 금지"):
        assert must in found["text"], must
    assert n_images == 5
    centered = found_center
    assert centered, "body text should be centered"
    result = story.check(post, "연애전쟁")
    assert result["checks"], result
    return f"story ok ({', '.join(sorted(methods))}; 4 quote subtitles, 2 internal links, {n_images} images)"


def twenty27_test(tmp):
    """The 2027 Naver search rules: common items from search pages, internal links only from my own posts,
    3 title candidates, no greeting, 3-line summary, 5-7 hashtags, share line."""
    import audit
    import briefing
    import links
    import render
    import story
    import writer

    assert "AI 브리핑" in audit.briefing_rules() and "AI 브리핑" in writer.system_prompt() and "AI 브리핑" in story.system_prompt()
    page = ('<a href="https://blog.naver.com/aa/223000000001" class="title_link">청년도약계좌 조건 비용 총정리</a>'
            '<a href="https://blog.naver.com/aa/223000000001" class="dsc_link">가입 조건과 신청 방법, 주의할 점</a>'
            '<a href="https://blog.naver.com/bb/223000000002">청년도약계좌 신청 방법과 주의사항</a>'
            '<a href="https://blog.naver.com/cc/223000000003">청년도약계좌 금리 비교 <b>추천</b></a>'
            '<a href="https://blog.naver.com/PostView.naver?blogId=x">x</a>')
    snippets = briefing.parse_snippets(page)
    assert len(snippets) == 3 and "주의할 점" in snippets[("aa", "223000000001")], snippets
    found = dict((label, hits) for label, hits, _ in briefing.facets(snippets.values(), "청년도약계좌 조건"))
    assert found.get("방법·절차") == 2 and found.get("주의사항") == 2 and "기준·조건·대상" not in found, found
    assert "빠짐없이" in briefing.prompt(briefing.facets(snippets.values())) and "직접 골라" in briefing.prompt([])

    history = [{"keyword": "청년도약계좌 금리", "title": "청년도약계좌 금리 비교", "url": "https://blog.naver.com/me/223000000010"},
               {"keyword": "강아지 사료", "title": "강아지 사료 추천", "url": "https://blog.naver.com/me/223000000011"},
               {"keyword": "청년도약계좌 해지", "title": "청년도약계좌 중도해지", "url": "", "draft": True},
               {"keyword": "청년도약계좌 신청", "title": "청년도약계좌 신청 방법",
                "url": "https://blog.naver.com/PostView.naver?blogId=me&logNo=223000000012"}]
    cands = links.candidates("x", "청년도약계좌 조건", items=history, setting="auto")
    assert [c["url"] for c in cands] == ["https://blog.naver.com/me/223000000012",
                                         "https://blog.naver.com/me/223000000010"], cands
    assert links.candidates("x", "청년도약계좌 조건", items=history, setting="off") == []
    assert "1. 청년도약계좌 신청 방법" in links.prompt(cands) and "http" not in links.prompt(cands)
    picked = links.resolve({"internal_links": links.picks([{"no": "2", "reason": "금리를 은행별로 비교한 표는 이 글에 있어요"},
                                                             {"no": 9, "reason": "없는 번호"}])}, cands)
    assert len(picked) == 1 and picked[0]["url"].endswith("223000000010") and picked[0]["place"] == "middle", picked
    fallback = links.resolve({"internal_links": []}, cands)
    assert [x["place"] for x in fallback] == ["middle", "bottom"] and all(x["reason"] for x in fallback), fallback
    assert links.resolve({"internal_links": [{"no": 1, "reason": "여기 클릭! https://x.y"}]}, cands)[0]["reason"] \
        in links.DEFAULT_REASONS, "no 클릭 / address in a reason"

    raw = {"title": "청년도약계좌 조건 청년도약계좌 신청까지 한 번에 정리해 드려요",
           "title_candidates": [{"type": "홈판형", "title": "청년도약계좌 조건, 신청 전 꼭 확인할 4가지"},
                                {"type": "정보형", "title": "청년도약계좌 조건과 신청 방법 총정리"}, "청년도약계좌 조건 모르면 손해인 이유"],
           "intro": ["안녕하세요, 여러분! 청년도약계좌 조건은 19~34세예요.", "아래에서 차례로 정리했어요."],
           "sections": SAMPLE["sections"], "summary": ["나이 19~34세", "은행 앱 신청", "심사 2~3주", "넷째 줄"],
           "tags": ["청년도약계좌", "청년적금"], "secondary_keywords": ["청년도약계좌 금리", "청년도약계좌 신청", "정부지원금"],
           "share_line": "청년도약계좌 조건 4가지, 3분이면 끝 https://bit.ly/x", "internal_links": [{"no": 1, "reason": "x"}]}
    out = writer._normalize(raw, "청년도약계좌 조건")
    assert out["title"] == "청년도약계좌 조건, 신청 전 꼭 확인할 4가지", out["title"]
    assert out["intro"][0] == "청년도약계좌 조건은 19~34세예요.", out["intro"]
    assert len(out["summary"]) == 3 and 5 <= len(out["tags"]) <= 7 and out["tags"][0] == "청년도약계좌조건", out["tags"]
    assert out["share_line"] == "청년도약계좌 조건 4가지, 3분이면 끝" and out["internal_links"] == [{"no": 1, "reason": "x"}]
    names = {c["name"]: c["ok"] for c in audit.checks(out, "청년도약계좌 조건")}
    assert names["제목 후보 3개 → 1개 확정"] and names["제목에 키워드 1번 (반복 없음)"] and names["첫 문장: 인사·잡담 없이 가치부터"]
    assert not {c["name"]: c["ok"] for c in audit.checks(dict(out, intro=["오늘 날씨가 춥네요. 조건은 이래요."]),
                                                         "청년도약계좌 조건")}["첫 문장: 인사·잡담 없이 가치부터"]
    sample_links = [dict(STORY_LINKS[0]), dict(STORY_LINKS[1])]
    blocks = render.blocks(out, [], sample_links)
    kinds = [b["type"] for b in blocks]
    summary_at = next(i for i, b in enumerate(blocks) if b["type"] == "text" and "핵심 3줄 요약" in b["text"])
    assert kinds.count("link") == 2 and max(i for i, k in enumerate(kinds) if k == "link") < summary_at, kinds
    assert "함께" not in "".join(b.get("text", "") for b in blocks)
    # story mode: the list-type title fits, the AI's title stays when it fits, greeting off the opening
    post = story.normalize(dict(STORY_RAW, opening=[["안녕하세요!", "“제발 헤어져라”"], ["그 커플은 어떤 선택을 했을까요."]]),
                           "연애전쟁")
    assert post["intro"][0] == "“제발 헤어져라”" and post["title"] == STORY_RAW["title"], post["intro"]
    assert story.title_form("연애전쟁 최종 선택 전 꼭 봐야 할 장면 3가지") and len(post["summary"]) == 3
    page = render.preview(out, [], {"score": 90, "checks": [], "stats": {"chars": 1, "chars_with_spaces": 1}},
                          "청년도약계좌 조건", [], tmp / "preview2027.html", blocks, [], links=sample_links,
                          points=[("방법·절차", 2, 3)]).read_text(encoding="utf-8")
    for must in ("홈판형", "최종 제목", "방법·절차", "외부 유입용 한 줄 멘트", "#청년도약계좌조건"):
        assert must in page, must
    return "2027 rules ok (briefing items, internal links, 3 titles, no greeting, 3-line summary, share line)"


DIARY_RAW = {
    "title": "겨울 딸기 고르는 법, 장 보기 전에 찾아본 오늘의 기록", "photo_kind": "daily",
    "title_candidates": [{"type": "홈판형", "title": "겨울 딸기 고르는 법, 오늘 알게 된 4가지 기록"},
                         {"type": "정보형", "title": "겨울 딸기 고르는 법 찾아본 날의 일기"},
                         {"type": "후킹형", "title": "겨울 딸기 고르는 법, 나는 여태 반대로 알았다"}],
    "intro": ["겨울 딸기 고르는 법이 문득 궁금했다. 꼭지까지 붉은 게 **잘 익은 딸기**라고 한다.", "나는 여태 크기만 봤다."],
    "quick_take": "꼭지 쪽까지 붉고 씨가 도드라진 딸기가 잘 익은 것이라고 한다. 물에 오래 담그지 않는 게 좋다더라.",
    "sections": [{"heading": f"딸기 장면 {i}", "paragraphs": ["오늘 읽은 글에서 알게 됐다. 생각보다 간단했다.", "나도 다음엔 그렇게 해야지 싶었다."],
                  "bullets": ["꼭지 확인"] if i == 1 else [],
                  "image": {"query_en": "fresh strawberries bowl", "query_ko": "딸기", "points": ["꼭지 확인"], "caption": "딸기"}}
                 for i in range(1, 5)],
    "summary": ["꼭지까지 붉은 것", "씨가 도드라진 것", "씻기 전에 꼭지 떼지 않기"],
    "outro": ["내일 장 보러 가면 꼭지부터 봐야겠다. 다들 어떻게 고르는지 궁금하다."],
    "tags": ["딸기", "겨울딸기", "딸기보관", "제철과일", "장보기"], "photos": {"top": "strawberries", "end": "strawberry"},
    "share_line": "겨울 딸기, 꼭지부터 보면 된대요",
}


def _jpeg(seed):
    from io import BytesIO
    from PIL import Image

    rnd = random.Random(seed)
    img = Image.new("RGB", (8, 8))
    img.putdata([(rnd.randrange(256),) * 3 for _ in range(64)])
    buf = BytesIO()
    img.resize((900, 600)).save(buf, "JPEG")
    return buf.getvalue()


def diary_test(tmp, browser):
    """The diary format from settings to editor: moved accounts, voice checks, photos (download retries, the AI's
    choice, no photo twice), related searches, layout."""
    import json

    import audit
    import config
    import diary
    import gemini
    import images
    import keywords
    import naver
    import render
    import seo
    import writer

    # old accounts move to the diary once; a later choice stays
    saved = config.SETTINGS_FILE
    config.SETTINGS_FILE = tmp / "settings.json"
    try:
        config.SETTINGS_FILE.write_text(json.dumps({"accounts": {"a": {"FORMAT": "story", "TONE": "mom40", "V2": "1"}}}))
        moved = config.load_account("a")
        assert moved["FORMAT"] == "diary" and moved["TONE"] == "diary", moved
        config.save_account("a", {"FORMAT": "story"})
        assert config.load_account("a")["FORMAT"] == "story"
        config.save_account("b", dict(config.ACCOUNT_DEFAULTS, FORMAT="seo"))
        assert config.load_account("b")["FORMAT"] == "seo"
    finally:
        config.SETTINGS_FILE = saved

    account = dict(config.ACCOUNT_DEFAULTS)
    assert writer.system_prompt(account).rstrip().endswith(diary.rules().rstrip()) and "일기" in diary.rules()
    assert "일기" not in writer.system_prompt()[:200]
    post = writer._diary_marks(writer._normalize(DIARY_RAW, "겨울 딸기 고르는 법"), account)
    assert post["mode"] == "diary" and post["title"] == DIARY_RAW["title"], post["title"]
    assert all(c["ok"] for c in diary.checks(post)), diary.checks(post)
    fake = dict(post, intro=["남편이 사 왔다. 내가 직접 먹어 봤는데 맛있었다. 여러분께 알려 드릴게요."])
    bad = {c["name"][:6] for c in diary.checks(fake) if not c["ok"]}
    assert len(bad) == 2, bad
    assert next(c for c in diary.checks(dict(fake, has_memo=True)) if "지어낸" in c["name"])["ok"]
    assert not any("질문형" in c["name"] for c in audit.checks(post, "겨울 딸기 고르는 법"))

    # related searches
    page = '<a href="?where=nexearch&amp;query=%EB%94%B8%EA%B8%B0+%EB%B3%B4%EA%B4%80%EB%B2%95&amp;sm=x">x</a>' \
           '<a href="?query=%EB%82%A0%EC%94%A8">x</a>'
    assert keywords.parse_search_links(page, "딸기") == ["딸기 보관법"]
    assert keywords.best("딸기 보관법", ["딸기 보관법 냉장", "냉장 딸기 보관법", "오늘 날씨", "딸기 세척"]) == \
        ["딸기 보관법 냉장", "딸기 세척"]
    assert seo.covers("딸기를 냉장고에 넣고 보관법을 봤다", "딸기 보관법") and not seo.covers("보관법\n딸기", "딸기 보관법")

    # article photos: "upload/" is not an ad; lazy photos; Daum addresses without a file ending
    html_page = ('<meta property="og:title" content="겨울 딸기 고르는 법"><img src="/blank.gif" data-src="https://i.kr/upload/1.jpg">'
                 '<img src="https://i.kr/ad/2.jpg"><img src="https://img1.daumcdn.net/thumb/R658/?fname=x">')

    class Answer:
        def __init__(self, ok=True, text="", content=b"", data=None, url=""):
            self.ok, self.text, self.content, self._data, self.url = ok, text, content, data, url

        def json(self):
            return self._data

    calls = []

    def fake_get(url, **k):
        calls.append(url)
        if "openverse" in url:
            q = k["params"]["q"].replace(" ", "-")
            return Answer(data={"results": [{"url": f"https://p.x/{q}-{i}.jpg", "width": 900} for i in range(9)]})
        if "wikimedia" in url:
            return Answer(data={})
        if url.endswith("-0.jpg"):
            return Answer(ok=False)  # the best match can't be downloaded: the next one is taken
        if url.startswith("https://news"):
            return Answer(text=html_page, url=url)
        return Answer(content=_jpeg(url))

    saved = images.requests.get, gemini.generate_json, images._used_file, images.news_photo_sources
    images.requests.get = fake_get
    images._used_file = lambda: tmp / "used.json"
    images.news_photo_sources = lambda q, n=10: [{"title": "", "uri": "https://news/1"}]
    seen = {}

    def choose(prompt, images=(), **k):
        seen["n"] = len(images)
        return {"picks": [{"slot": i, "photo": i * 2} for i in range(6)]}

    try:
        assert images.article_images("https://news/1")[3] == ["https://i.kr/upload/1.jpg",
                                                              "https://img1.daumcdn.net/thumb/R658/?fname=x"]
        gemini.generate_json = choose
        pics = images.make(post, "겨울 딸기 고르는 법", account, tmp, seed="d1")
        assert seen["n"] >= 6 and [p["place"] for p in pics] == ["top"] + [("section", i) for i in range(4)] + \
            ["summary", "end"], pics
        assert all(Path(p["path"]).exists() for p in pics) and sum(str(p["path"]).endswith(".jpg") for p in pics) == 6
        first = set(json.loads((tmp / "used.json").read_text()))
        assert len(first) == 6

        def busy(*a, **k):
            raise gemini.GeminiError("한도")

        gemini.generate_json = busy  # no AI answer: photos still go in, and none of them twice
        (tmp / "second").mkdir()
        again = images.make(dict(post, photo_kind="news"), "겨울 딸기 고르는 법", account, tmp / "second", seed="d2")
        assert sum(str(p["path"]).endswith(".jpg") for p in again) == 6, again
        assert "출처" in again[0]["caption"], again[0]
        assert len(json.loads((tmp / "used.json").read_text())) == 12
    finally:
        images.requests.get, gemini.generate_json, images._used_file, images.news_photo_sources = saved

    blocks = render.diary_blocks(post, pics, STORY_LINKS, "📔 2026년 12월 26일 토요일")
    text = "\n".join(b.get("text", "") for b in blocks)
    assert blocks[0]["type"] == "image" and text.index("12월 26일") < text.index("문득 궁금했다") < \
        text.index("오늘의 한 줄") < text.index("오늘의 3줄 메모") < text.index("내일 장 보러"), text
    assert [b["type"] for b in blocks].count("quote") == 4 and [b["type"] for b in blocks].count("link") == 2
    assert render.diary_lines("그는 **좋다. 정말** 말했다. 끝.") == ["그는 **좋다. 정말** 말했다.", "끝."]
    result = seo.analyze(post, "겨울 딸기 고르는 법", [], "short", len(pics))
    render.preview(post, pics, result, "겨울 딸기 고르는 법", [], tmp / "diary.html", blocks,
                   audit.self_audit(post, "겨울 딸기 고르는 법", result, mode="diary"))
    if browser:
        with naver.Session("selftest", headless=True) as s:
            s.page.goto((config.BASE_DIR / "tests" / "mock_editor.html").resolve().as_uri())
            editor = naver.Editor(s.page)
            editor.wait_ready(timeout=20)
            _, n = naver.fill(editor, post["title"], blocks)
            body = s.page.inner_text(".se-content")
        assert n == 7 and body.index("12월 26일") < body.index("딸기 장면 1") < body.index("딸기 장면 4") < \
            body.index("오늘의 3줄 메모") < body.index("내일 장 보러"), (n, body)
    return "diary ok (accounts moved, voice checks, 6 photos + memo card, retries, no photo twice)"


def image_fallback_test(tmp):
    """Photos still go up when the photo button and file input don't work (paste, then drop)."""
    import config
    import naver

    photo = tmp / "fallback.jpg"
    __import__("PIL.Image", fromlist=["Image"]).new("RGB", (800, 500), (120, 140, 160)).save(photo)
    results = []
    with naver.Session("selftest", headless=True) as s:
        for broken in (["_upload_chooser"], ["_upload_chooser", "_upload_input"],
                       ["_upload_chooser", "_upload_input", "paste"]):
            s.page.goto((config.BASE_DIR / "tests" / "mock_editor.html").resolve().as_uri())
            editor = naver.Editor(s.page)
            editor.wait_ready(timeout=20)
            editor.dismiss_popups()
            editor.start_body()

            def fail(*a, **k):
                raise naver.EditorError("disabled for the test")

            for name in broken:
                if name == "paste":
                    real = editor._file_js
                    editor._file_js = lambda p, ev, real=real: fail() if ev == "paste" else real(p, ev)
                else:
                    setattr(editor, name, fail)
            results.append(editor.add_image(photo))
            assert editor.image_count() == 1
    assert results == ["파일 입력칸", "붙여넣기", "끌어놓기"], results
    return "image fallbacks ok (" + ", ".join(results) + ")"


def run(report=None, browser=True):
    lines = []
    try:
        import config
        import images
        import keywords
        import render
        import secure_store
        import seo
        import timeslots

        tmp = Path(tempfile.mkdtemp())
        rnd = random.Random(1)
        for style in images.STYLES:
            images.title_card(SAMPLE["thumbnail_title"], "청년도약계좌", style, rnd, tmp / f"t-{style}.png", "내 블로그")
            images.section_card(1, SAMPLE["sections"][0]["heading"], ["나이 19~34세", "소득 기준"], style, rnd,
                                tmp / f"s-{style}.png")
            images.summary_card(SAMPLE["summary"], "청년도약계좌", style, rnd, tmp / f"m-{style}.png")
        lines.append(f"images ok ({len(list(tmp.glob('*.png')))} cards)")

        account = dict(config.ACCOUNT_DEFAULTS, IMAGE_SOURCE="card", IMAGE_COUNT="6", IMAGE_STYLE="auto")
        pics = images.make(SAMPLE, "청년도약계좌 조건", account, tmp, seed="selftest")
        assert len(pics) == 5 and pics[0]["place"] == "top" and pics[-1]["place"] == "summary", pics  # cards only: no end photo
        result = seo.analyze(SAMPLE, "청년도약계좌 조건", ["청년도약계좌 신청", "청년도약계좌 금리"], "short", len(pics))
        assert 0 <= result["score"] <= 100 and result["checks"], result
        lines.append(f"seo ok (score {result['score']})")
        blocks = render.blocks(SAMPLE, pics)
        render.preview(SAMPLE, pics, result, "청년도약계좌 조건", ["청년도약계좌 신청"], tmp / "preview.html")
        assert sum(1 for b in blocks if b["type"] == "image") == 5
        assert images.middle_sections(5, 1) == [2] and images.middle_sections(4, 3) == [1, 2, 3]
        assert seo.similarity("가나다라마바사아자차", "가나다라마바사아자차") == 1.0

        ac = keywords.parse_naver_autocomplete({"items": [[["청년도약계좌 조건"], ["청년도약계좌 금리"]]]})
        assert ac == ["청년도약계좌 조건", "청년도약계좌 금리"], ac
        rel = keywords.parse_naver_related('<div class="related_srch"><a class="keyword"><div class="tit">청년적금</div></a></div>')
        assert rel == ["청년적금"], rel
        ranks = keywords.parse_blog_results('<a href="https://blog.naver.com/abc/223000000001">'
                                            '<a href="https://blog.naver.com/me/223000000002">')
        assert ranks == [("abc", "223000000001"), ("me", "223000000002")], ranks
        merged = keywords.merge("청년도약계좌", ["청년도약계좌 조건"], ["청년적금"], ["청년도약계좌 조건", "청년도약계좌 해지"])
        assert merged["ranked"][0] == "청년도약계좌 조건", merged
        links = keywords.NAVER_ARTICLE.findall('<a href="https://n.news.naver.com/mnews/article/123/0000001">'
                                               '<a href="https://m.entertain.naver.com/article/111/0000002">')
        assert links == ["https://n.news.naver.com/mnews/article/123/0000001",
                         "https://m.entertain.naver.com/article/111/0000002"], links
        page = ('<meta content="https://img/a.jpg" property="og:image"><meta property="og:article:author" '
                'content="톱스타뉴스">')
        assert images._meta(page, "og:image") == "https://img/a.jpg"
        assert images._meta(page, "og:article:author") == "톱스타뉴스"
        assert seo.clean("<b>희망등록 신청서</b> 접수<br>") == "희망등록 신청서 접수"
        import gemini

        fixed = gemini._parse_json('{"t": "질병관리청 "다발-계통 위축" 등", "x": [1, 2,]}')
        assert fixed == {"t": '질병관리청 "다발-계통 위축" 등', "x": [1, 2]}, fixed
        real_json = gemini.generate_json
        gemini.generate_json = lambda *a, **k: [{"자리": 0, "번호": 0, "인물명": "질병관리청"}]  # a bare list answer
        plan = images.assign_story_photos({"keyword": "k", "opening_image": {"who": "x"}, "sections": []},
                                          [{"title": "t", "outlet": "o", "path": "p"}])
        gemini.generate_json = real_json
        assert plan["opening"] == (0, "질병관리청"), plan
        assert render.inline("<strong>꼭</strong>") == "<b>꼭</b>"
        import story as story_mod

        sb = render.story_blocks(story_mod.normalize(STORY_RAW, "x"), [], None, ["톱스타뉴스"])
        q = next(i for i, b in enumerate(sb) if b["type"] == "quote")
        assert sb[q - 1]["html"].endswith("<p><br></p><p><br></p>"), "2 empty lines before a subtitle"
        assert sb[q + 1]["html"].startswith("<p><br></p><p><br></p>"), "2 empty lines after a subtitle"
        real_get = keywords._get

        class Page:
            ok = True

            def __init__(self, text):
                self.text = text

        pages = {"bing.com": Page('<rss><item><link>http://www.bing.com/news/apiclick.aspx?ref=x&amp;url=https%3a%2f%2fwww.yna.co.kr%2fview%2fAKR1&amp;c=1</link></item></rss>'),
                 "daum.net": Page('<a href="https://v.daum.net/v/20261125123045678">x</a>'),
                 "naver.com": Page("")}
        keywords._get = lambda url, **k: next(v for key, v in pages.items() if key in url)
        try:
            links = keywords.news_article_links("질병청", 5)
        finally:
            keywords._get = real_get
        assert links == ["https://v.daum.net/v/20261125123045678", "https://www.yna.co.kr/view/AKR1"], links
        assert secure_store.decrypt(secure_store.encrypt("secret")) == "secret"
        assert timeslots.next_slot(timeslots.parse("09:30,19:30"), seed="a") is not None
        assert "Asia/Seoul" in str(timeslots.KST) or str(timeslots.KST) == "KST"
        # blog SEO editor rules: placeholders never reach Naver, made-up numbers and jargon get flagged
        import audit
        import render
        import writer
        clean_post = audit.scrub({"intro": ["좋아요 [VERIFY: 2026 금리]", "[IMAGE: 은행 앱]"], "title": "제목 [INTERNAL LINK: x]"})
        assert clean_post == {"intro": ["좋아요"], "title": "제목"}, clean_post
        assert audit.unverified_numbers("금리 4.5%, 가입자 120만 명, 3가지", "금리는 4.5%") == ["120"]
        assert "검색 의도" in audit.editor_rules() and "검색 의도" in writer.system_prompt()
        quick = dict(SAMPLE, quick_take="청년도약계좌는 19~34세가 은행 앱에서 신청해요. 심사는 2~3주 걸리고 소득 기준을 먼저 확인하세요.")
        names = {c["name"]: c["ok"] for c in audit.checks(quick, "청년도약계좌 조건", "19~34세 2~3주")}
        assert names["한줄 요약 (도입부 바로 뒤)"] and names["자리표시·링크 없음"] and names["조사 메모에 있는 숫자만"], names
        jargon = dict(quick, outro=["SEO 키워드 정리였어요"])
        assert not {c["name"]: c["ok"] for c in audit.checks(jargon, "청년도약계좌 조건")}["AI 상투어·영어 SEO 용어 없음"]
        text = "".join(b.get("text", "") for b in render.blocks(quick, []))
        assert text.index("한줄 요약") < text.index("청년도약계좌 조건은?"), text[:200]
        rows = audit.self_audit(quick, "청년도약계좌 조건", {"score": 90}, "19~34세 2~3주")
        assert len(rows) == 11 and all(s in ("PASS", "FLAG") for s, _, _ in rows), rows
        rows = audit.self_audit(dict(quick, link_topics=["청년도약계좌 금리"]), "청년도약계좌 조건", {"score": 90}, links=[])
        assert "[내부링크 삽입 위치: 추천 주제] 청년도약계좌 금리" in rows[-2][2], rows[-2]
        lines.append(twenty27_test(tmp))
        lines.append(diary_test(tmp, browser))
        # 조회수 진단: visitor counter parsing, run log, and advisory audit checks never lower the score
        import diagnose
        import keywords as kw_mod

        class VisitorPage:
            text = '<visitorcnts><visitorcnt id="20261214" cnt="120" /><visitorcnt id="20261215" cnt="40" /></visitorcnts>'
        saved_get = kw_mod._get
        kw_mod._get = lambda url, **k: VisitorPage()
        try:
            assert diagnose.visitors("someblog") == [("2026-12-14", 120), ("2026-12-15", 40)]
        finally:
            kw_mod._get = saved_get
        assert all(c["weight"] == 0 for c in audit.checks(dict(SAMPLE), "청년도약계좌 조건", "x"))
        lines.append("parsers ok")

        if browser:
            lines.append(browser_test(blocks, tmp))
            lines.append(story_browser_test(tmp))
            lines.append(image_fallback_test(tmp))
            lines.append(login_keep_test())
        text = "OK\n" + "\n".join(lines)
        code = 0
    except Exception:
        text = "FAIL\n" + "\n".join(lines) + "\n" + traceback.format_exc()
        code = 1
    if report:
        Path(report).write_text(text, encoding="utf-8")
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else None, browser="--no-browser" not in sys.argv))
