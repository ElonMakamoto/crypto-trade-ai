"""🩺 조회수 진단: why an account's views dropped, from the account's own records and Naver's public pages.

It looks at four things and says which one explains the drop:
1. 방문자 추이     — the blog's daily visitor counts (Naver's public visitor counter, last days)
2. 글이 올라갔나   — per day: published / saved as draft (저품질 gate) / login lost / failed / skipped
3. 검색에 나오나   — each recent post searched by its exact title on Naver's blog tab: a post that doesn't show
                     even for its own title is 누락 (left out of search), the usual sign of 저품질
4. 순위            — the blog-tab rank already checked for each post's keyword
"""
import re
import time
from collections import Counter, defaultdict

import config
import keywords

VISITOR_URLS = ("https://blog.naver.com/NVisitorgp4Ajax.naver", "https://blog.naver.com/NVisitorgp4Ajax.nhn")


def visitors(blog_id):
    """[(YYYY-MM-DD, count)] for the last few days from Naver's visitor counter ([] if not reachable)."""
    if not blog_id:
        return []
    for url in VISITOR_URLS:
        r = keywords._get(url, params={"blogId": blog_id})
        if not r:
            continue
        found = re.findall(r'id="(\d{8})"\s+cnt="(\d+)"', r.text)
        if found:
            return [(f"{d[:4]}-{d[4:6]}-{d[6:]}", int(c)) for d, c in sorted(found)]
    return []


def daily_activity(aid, days=14):
    """{date: Counter(status)} for the last `days` days from the run log, with history as a fallback."""
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    by_day = defaultdict(Counter)
    for r in config.load_runs(aid):
        if r.get("time", "") >= cutoff:
            by_day[r["time"][:10]][r["status"]] += 1
    # days before the run log existed (older versions logged only what reached Naver): use the history
    for h in config.load_history(aid):
        day = h.get("time", "")[:10]
        if day >= cutoff and day not in by_day or (day in by_day and by_day[day].get("_history")):
            by_day[day]["draft" if h.get("draft") else "published"] += 1
            by_day[day]["_history"] = 1
    for c in by_day.values():
        c.pop("_history", None)
    return by_day


def title_search(aid, limit=8):
    """Recent published posts searched by their own title: [(title, found or None if Naver unreachable)]."""
    blog_id = config.load_account(aid).get("BLOG_ID")
    out = []
    posts = [h for h in config.load_history(aid) if h.get("url") and not h.get("draft")][-limit:]
    for h in posts:
        rank = keywords.naver_rank(h.get("title", ""), h.get("blog_id") or blog_id, h.get("log_no"))
        out.append((h.get("title", ""), None if rank["blog_rank"] is None else rank["blog_rank"] > 0, h))
        time.sleep(1.5)
    return out


def run(aid, check_search=True):
    """Print the diagnosis for one account and return {"causes": [...], "advice": [...]}."""
    account = config.load_account(aid)
    blog_id = account.get("BLOG_ID")
    print(f"🩺 조회수 진단 — {config.account_label(aid)} (blog.naver.com/{blog_id or '?'})")
    causes, advice = [], []

    # 1. visitors
    counts = visitors(blog_id)
    if counts:
        print("① 방문자: " + " · ".join(f"{d[5:]} {c}" for d, c in counts))
        if len(counts) >= 4:
            before = sum(c for _, c in counts[:len(counts) // 2]) / (len(counts) // 2)
            after = sum(c for _, c in counts[len(counts) // 2:]) / (len(counts) - len(counts) // 2)
            if before and after < before * 0.7:
                print(f"   → 최근 며칠 평균 {after:.0f}명, 그 전 {before:.0f}명 ({(after / before - 1):+.0%})")
    else:
        print("① 방문자: 네이버 방문자 수를 가져오지 못했어요 (블로그 관리 → 통계에서 확인하세요)")

    # 2. did posts go up?
    days = daily_activity(aid)
    today = time.time()
    dates = [time.strftime("%Y-%m-%d", time.localtime(today - i * 86400)) for i in range(13, -1, -1)]
    labels = {"published": "발행", "draft": "임시저장", "login": "로그인 풀림", "failed": "실패", "skipped": "쉼"}
    print("② 최근 14일 글 올리기:")
    for d in dates:
        c = days.get(d, Counter())
        text = ", ".join(f"{labels.get(k, k)} {v}" for k, v in c.items()) or "기록 없음 (프로그램이 꺼져 있었거나 자동 올리기 꺼짐)"
        print(f"   {d[5:]}  {text}")
    total = Counter()
    for d in dates:
        total.update(days.get(d, Counter()))
    no_post_days = sum(1 for d in dates[-7:] if not days.get(d, Counter())["published"])
    if no_post_days >= 4:
        causes.append(f"최근 7일 중 {no_post_days}일은 발행된 글이 없어요 — 새 글이 끊기면 블로그 방문자가 바로 줄어요.")
    if total["login"]:
        causes.append(f"로그인이 풀려서 {total['login']}번 못 올렸어요.")
        advice.append("🔑 네이버 로그인을 다시 하세요 (최신 버전은 QR 로그인도 유지돼요).")
    week = Counter()
    for d in dates[-7:]:
        week.update(days.get(d, Counter()))
    if week["draft"] and week["draft"] >= week["published"]:
        reasons = Counter()
        for h in config.load_history(aid)[-30:]:
            for g in h.get("gate") or []:
                kind = next((name for key, name in (("형식 점수", "형식 점수 75점 미만"), ("짧", "본문이 짧음"),
                                                    ("사진", "사진 없음"), ("위험 단어", "위험 단어"))
                             if key in g), g[:20])
                reasons[kind] += 1
        why = ", ".join(r for r, _ in reasons.most_common(3)) or "형식 점수 75점 미만 등"
        causes.append(f"최근 7일 글 {week['draft']}개가 공개되지 않고 임시저장됐어요 (저품질 예방 기준: {why}).")
        advice.append("네이버 블로그 → 글쓰기 → 임시저장 글에서 확인해 발행하세요. 이번 업데이트로 자체 점검 항목은 "
                      "점수에서 빠져서 임시저장이 줄어들어요.")
    if total["failed"]:
        last = [r["detail"] for r in config.load_runs(aid) if r["status"] == "failed"][-3:]
        causes.append(f"{total['failed']}번 실패했어요 (최근: {' / '.join(x[:60] for x in last)}).")
        if any("429" in x or "quota" in x.lower() or "한도" in x for x in last):
            advice.append("Gemini 무료 사용량이 바닥났어요. 계정 수를 줄이거나 다른 구글 계정의 API 키를 쓰세요.")

    # 3. search exposure
    if check_search and blog_id:
        print("③ 최근 글이 자기 제목으로 검색되나요? (안 나오면 '누락' = 저품질 신호)")
        results = title_search(aid)
        checked = [r for r in results if r[1] is not None]
        for title, found, _ in results:
            print(f"   {'✅ 나옴' if found else ('❌ 누락' if found is False else '… 확인 못 함')}  {title[:40]}")
        missing = [r for r in checked if not r[1]]
        if checked and len(missing) / len(checked) >= 0.5:
            causes.append(f"최근 글 {len(checked)}개 중 {len(missing)}개가 자기 제목으로도 검색되지 않아요 "
                          "— 네이버가 이 블로그 글을 검색에서 빼고 있어요 (저품질·누락 의심).")
            advice += [
                "며칠(3~7일) 자동 올리기를 쉬거나 하루 1개로 줄이세요 (⚙ 글 설정 → 하루 최대 1).",
                "기사 사진을 그대로 가져다 쓰는 글을 줄이세요: ⚙ 글 설정 → 사진 종류를 '인터넷 사진' 또는 '디자인 카드만'으로 "
                "바꾸면 기사형 글도 언론사 사진 없이 올라가요 (남의 사진 중복은 누락의 흔한 원인).",
                "같은 PC·같은 인터넷에서 여러 계정이 비슷한 소식을 올리면 묶여서 평가될 수 있어요. 계정마다 주제를 겹치지 "
                "않게 하고, 올리는 시간을 서로 떨어뜨리세요.",
                "누락된 글을 지우거나 고치지 말고 그대로 두세요 (삭제·대량 수정은 오히려 신호가 나빠져요).",
            ]
        elif checked:
            print(f"   → {len(checked) - len(missing)}/{len(checked)}개 검색됨: 검색 누락(저품질) 신호는 약해요.")

    # 4. ranks already checked
    ranked = [h for h in config.load_history(aid)[-20:] if h.get("blog_rank") is not None and not h.get("draft")]
    if ranked:
        top = sum(1 for h in ranked if h["blog_rank"])
        print(f"④ 키워드 순위: 최근 {len(ranked)}개 중 {top}개가 블로그탭 1페이지")
        if top == 0 and len(ranked) >= 5:
            causes.append("최근 글이 키워드로는 1페이지에 하나도 없어요 — 경쟁이 센 키워드만 골랐거나 노출이 막혔어요.")
            advice.append("⚙ 글 설정 → 주제를 조금 더 좁은 롱테일(예: '○○ 신청 방법 2026')로 바꿔 보세요.")

    if not causes:
        causes.append("이 프로그램 기록으로는 뚜렷한 원인이 안 보여요: 글은 올라가고 검색에도 나와요. 계절(연말)·관심이 "
                      "식은 주제·네이버 검색 반영 변화일 수 있어요.")
        advice.append("요즘 뜨는 주제(🤖 자동 주제)로 바꾸거나, 예전에 조회수가 많던 글과 비슷한 주제를 이어서 써 보세요.")
    print("\n🔎 원인")
    for c in causes:
        print(f"   • {c}")
    print("🛠 이렇게 해 보세요")
    for a in dict.fromkeys(advice):
        print(f"   • {a}")
    print()
    return {"causes": causes, "advice": list(dict.fromkeys(advice)), "visitors": counts}
