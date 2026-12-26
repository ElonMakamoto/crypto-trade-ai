"""One round for one account: keyword -> related searches -> research -> post -> SEO gate -> images -> Naver.

Command line (for testing):
    python main.py --account a --dry-run            # write the post + images + preview, don't post
    python main.py --account a --keyword "청년도약계좌 조건"
    python main.py --account a --ranks              # check where earlier posts show in Naver search
"""
import argparse
import json
import re
import time
from datetime import datetime

import config
import audit
import diary
import images
import keywords
import links
import naver
import render
import writer


def show_plan(post, link_items, points, account):
    """The 2027 output in the log: title candidates, common items, internal links, hashtags, share line."""
    for line in audit.plan_lines(post, link_items, points, links_off=not links.enabled(account)):
        print(line)


def make_story_post(aid, account, keyword=None):
    """연애 categories: a news-story post in the reference style."""
    import story

    result = story.generate(aid, account, keyword)
    keyword, post = result["keyword"], result["post"]
    out_dir = config.output_dir(aid) / f"{datetime.now():%Y%m%d-%H%M}_{images.slug(keyword)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    pics = images.make_story(post, keyword, account, out_dir, result["sources"], seed=f"{aid}{time.time()}")
    # this blog's own related posts, in the body (no [함께보면 좋은 글] list at the end)
    link_items = links.resolve(post, result.get("link_candidates") or [])
    photo_outlets = list(dict.fromkeys(p["caption"].split("출처: ", 1)[1] for p in pics if "출처: " in p["caption"]))
    blocks = render.story_blocks(post, pics, None, photo_outlets or post.get("sources_used") or result["outlets"][:3],
                                 love=config.is_love(account.get("TOPIC")), links=link_items)
    final = result["seo"]
    final["checks"].append({"ok": 8 <= len(pics) <= 10, "weight": 0, "name": "사진 8~10장", "detail": f"{len(pics)}장",
                            "fix": ""})
    off = not links.enabled(account)
    rows = audit.self_audit(post, keyword, final, result["notes"], mode="story", links=link_items, links_off=off)
    print(audit.report(rows))
    show_plan(post, link_items, result.get("briefing"), account)
    page = render.preview(post, pics, final, keyword, result["related"]["ranked"] or result["outlets"],
                          out_dir / "미리보기.html", blocks, rows, links=link_items, points=result.get("briefing"))
    job = {"aid": aid, "keyword": keyword, "post": post, "seo": final, "related": result["related"], "must": [],
           "notes": result["notes"], "sources": result["sources"], "links": link_items,
           "briefing": result.get("briefing") or [],
           "images": [{"path": str(p["path"]), "caption": p["caption"], "place": p["place"]} for p in pics],
           "blocks": blocks, "preview": str(page), "dir": str(out_dir), "topic": account["TOPIC"], "audit": rows}
    (out_dir / "post.json").write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"📝 '{post['title']}' — 형식 점수 {final['score']}점, 공백 제외 {final['stats']['chars']:,}자, 사진 {len(pics)}장")
    print(f"   미리보기: {page}")
    return job


def make_post(aid, keyword=None):
    """Write the post and its images (nothing is uploaded). Returns the job dict saved as post.json."""
    account = config.load_account(aid)
    is_diary = diary.is_diary(account)
    if not is_diary and (config.is_love(account.get("TOPIC")) or account.get("FORMAT") == "story"):
        return make_story_post(aid, account, keyword)
    result = writer.generate(aid, account, keyword)
    keyword, post = result["keyword"], result["post"]
    out_dir = config.output_dir(aid) / f"{datetime.now():%Y%m%d-%H%M}_{images.slug(keyword)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    pics = images.make(post, keyword, account, out_dir, seed=f"{aid}{time.time()}")
    link_items = links.resolve(post, result.get("link_candidates") or [])
    blocks = render.diary_blocks(post, pics, link_items, diary.date_line()) if is_diary else \
        render.blocks(post, pics, link_items)
    from seo import analyze

    final = analyze(post, keyword, result["must"], account.get("LENGTH", config.AUTO), n_images=len(pics),
                    notes=result["notes"])
    rows = audit.self_audit(post, keyword, final, result["notes"], mode="diary" if is_diary else "seo", links=link_items,
                            links_off=not links.enabled(account))
    print(audit.report(rows))
    show_plan(post, link_items, result.get("briefing"), account)
    page = render.preview(post, pics, final, keyword, result["related"]["ranked"], out_dir / "미리보기.html",
                          blocks, audit_rows=rows, links=link_items, points=result.get("briefing"))
    job = {"aid": aid, "keyword": keyword, "post": post, "seo": final, "related": result["related"],
           "must": result["must"], "notes": result["notes"], "links": link_items,
           "briefing": result.get("briefing") or [],
           "images": [{"path": str(p["path"]), "caption": p["caption"], "place": p["place"]} for p in pics],
           "blocks": blocks, "preview": str(page), "dir": str(out_dir), "topic": account.get("TOPIC"), "audit": rows}
    (out_dir / "post.json").write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"📝 '{post['title']}' — SEO {final['score']}점, 공백 제외 {final['stats']['chars']:,}자, 이미지 {len(pics)}장")
    print(f"   미리보기: {page}")
    return job


def posted_today(aid):
    today = time.strftime("%Y-%m-%d")
    return [h for h in config.load_history(aid) if h.get("time", "").startswith(today) and not h.get("draft")]


def quality_gate(job, account):
    """저품질 예방: reasons this post should not go public now ([] = fine). Posts that fail are saved as drafts."""
    if account.get("SAFE_MODE", "1") != "1":
        return []
    reasons = []
    stats, score = job["seo"]["stats"], job["seo"]["score"]
    if score < 75:
        reasons.append(f"형식 점수 {score}점 (75점 미만)")
    if stats.get("chars_with_spaces", stats["chars"]) < 1300:
        reasons.append(f"본문이 짧아요 ({stats.get('chars_with_spaces', stats['chars'])}자)")
    if not any(b["type"] == "image" for b in job["blocks"]):
        reasons.append("사진이 없어요")
    risky = [c for c in job["seo"]["checks"] if "위험 단어" in c["name"] and not c["ok"]]
    if risky:
        reasons.append(f"위험 단어: {risky[0]['detail']}")
    return reasons


def pace_check(aid, account):
    """저품질 예방: too many posts today, or the last one too recent -> a reason to wait ("" = fine)."""
    if account.get("SAFE_MODE", "1") != "1":
        return ""
    today = posted_today(aid)
    limit = int(account.get("DAILY_MAX") or 2)
    if len(today) >= limit:
        return f"오늘 이미 {len(today)}개를 올렸어요 (하루 최대 {limit}개)"
    if today:
        last = time.mktime(time.strptime(today[-1]["time"], "%Y-%m-%d %H:%M"))
        if time.time() - last < 3 * 3600:
            return "마지막 글을 올린 지 3시간이 안 됐어요"
    return ""


def publish_job(job):
    """Upload a prepared post to the account's Naver blog and record it."""
    aid = job["aid"]
    account = config.load_account(aid)
    publish = account.get("PUBLISH", "publish") == "publish"
    problems = quality_gate(job, account)
    if publish and problems:
        print("🛡 저품질 예방: 이 글은 공개하지 않고 임시저장해요 — " + " / ".join(problems))
        print("   (확인하고 고친 뒤 네이버에서 직접 발행하세요. 끄려면 ⚙ 글 설정 → 저품질 예방 해제)")
        publish = False
    from pathlib import Path

    # the Naver category set for this app category (⚙ 카테고리 연결), else the account's, else the AI's pick
    preferred = config.category_map().get(job.get("topic") or account.get("TOPIC"), "") or account.get("CATEGORY", "")

    def pick(names):
        names = [re.sub(r"\s*\(\d+\)$", "", n).strip() for n in names]  # "연예뉴스 (12)" -> "연예뉴스"
        names = [n for n in dict.fromkeys(names) if n and n not in ("전체보기", "카테고리")]
        print("   블로그 카테고리: " + ", ".join(names))
        config.save_account(aid, {"BLOG_CATEGORIES": "|".join(names)})
        choice, how = writer.pick_category(names, job["post"], job["keyword"], preferred)
        if choice:
            print(f"   📁 {choice} ({how})")
            if not account.get("CATEGORY") and how in ("AI가 고름", "제목과 가장 비슷한 카테고리") \
                    and not config.category_map().get(job.get("topic") or account.get("TOPIC")):
                # keep posting this account's topic into the same category (Naver rewards topic consistency)
                config.save_account(aid, {"CATEGORY": choice})
                print("   (이 카테고리로 계속 올려요. 바꾸려면 ⚙ 글 설정 → 카테고리)")
        return choice

    result = naver.post(aid, job["post"]["title"], job["blocks"], job["post"]["tags"], publish=publish,
                        shot_dir=Path(job["dir"]), pick_category=pick)
    config.add_history(aid, {
        "keyword": job["keyword"], "title": job["post"]["title"], "url": result["url"], "log_no": result["log_no"],
        "draft": result["draft"], "blog_id": result["blog_id"], "score": job["seo"]["score"], "chars": job["seo"]["stats"]["chars"],
        "images": result["images"], "json": str(Path(job["dir"]) / "post.json"), "gate": problems,
        "topic": job.get("topic") or account.get("TOPIC"), "tags": job["post"].get("tags", []),
        "share_line": job["post"].get("share_line", ""), "links": [x["url"] for x in job.get("links") or []],
        "blog_rank": None, "main_page": None, "rank_checked": ""})
    config.add_run(aid, "draft" if result["draft"] else "published", " / ".join(problems))
    if result["url"]:
        print(f"✅ 발행 완료: {result['url']}")
        if job["post"].get("share_line"):
            print(f"📣 인스타그램 등에 올릴 멘트: {job['post']['share_line']} {result['url']}")
            print("   (📈 올린 글·검색 노출 → 📋 공유 멘트 복사)")
    return result


def run_round(aid, dry_run=False, keyword=None):
    job = make_post(aid, keyword)
    if dry_run:
        return job
    publish_job(job)
    return job


def check_ranks(aid, days=30, force=False):
    """Where this account's recent posts show in Naver search (blog tab rank, main search page).
    Checked at most once every 12 hours per post unless force=True."""
    items = config.load_history(aid)
    blog_id = config.load_account(aid).get("BLOG_ID")
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    recent = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 12 * 3600))
    changed = 0
    for item in items:
        if item.get("draft") or not item.get("url") or item.get("time", "") < cutoff:
            continue
        if not force and item.get("rank_checked", "") > recent:
            continue
        rank = keywords.naver_rank(item["keyword"], item.get("blog_id") or blog_id, item.get("log_no"))
        if rank["blog_rank"] is None:
            continue  # Naver not reachable now
        item.update(rank, rank_checked=time.strftime("%Y-%m-%d %H:%M"))
        changed += 1
        where = f"블로그탭 {rank['blog_rank']}위" if rank["blog_rank"] else "블로그탭 1페이지 밖"
        print(f"📈 {item['keyword']}: {where}{' · 통합검색 노출' if rank['main_page'] else ''}")
        time.sleep(2)
    if changed:
        config.save_history(aid, items)
    return items


def main():
    parser = argparse.ArgumentParser(description="Naver Blog Auto (command line)")
    parser.add_argument("--account", default="a", choices=list(config.ACCOUNTS))
    parser.add_argument("--keyword")
    parser.add_argument("--dry-run", action="store_true", help="write only, don't post")
    parser.add_argument("--login", action="store_true", help="open the browser to log in to Naver")
    parser.add_argument("--ranks", action="store_true", help="check search ranks of recent posts")
    parser.add_argument("--topic", help="category for this run, e.g. love_show (see config.CHOICES['TOPIC'])")
    args = parser.parse_args()
    if args.login:
        print(naver.login(args.account))
    elif args.ranks:
        check_ranks(args.account, force=True)
    else:
        if args.topic:
            config.save_account(args.account, {"TOPIC": args.topic})
        run_round(args.account, dry_run=args.dry_run, keyword=args.keyword)


if __name__ == "__main__":
    main()
