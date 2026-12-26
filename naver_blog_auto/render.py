"""Turns a written post + its images into editor blocks (pasted into Naver's SmartEditor) and a preview page."""
import html
import re

import seo


def inline(text):
    """Plain text with **bold** (or AI-written <b> tags) -> safe HTML with real bold."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(seo.untag(text)))


HEADING_STYLE = "font-size:24px;font-weight:bold;"


CENTER = "text-align:center;"


def heading_html(text):
    """Every heading the same: big, bold and centered (pasted on its own so it never picks up the text around it)."""
    plain = seo.clean(text)
    return f'<p style="{CENTER}"><span style="{HEADING_STYLE}"><b>{html.escape(plain)}</b></span></p>'


BODY_STYLE = "font-size:19px;font-weight:normal;"


def para_html(text):
    # an explicit normal style, so body text never takes on the big bold of the heading above it
    return f'<p style="{CENTER}"><span style="{BODY_STYLE}">{inline(text)}</span></p>'


GAP = "<p><br></p>"


def caption_html(text):
    return f'<p style="text-align:center;"><span style="color:#888888;font-size:13px;">▲ {inline(text)}</span></p>'


def quick_html(text, title="📌 한줄 요약"):
    return (f'<p style="{CENTER}"><span style="{BODY_STYLE}"><b>{title}</b></span></p>'
            f'<p style="{CENTER}"><span style="{BODY_STYLE}">{inline(text)}</span></p>')


SUMMARY_TITLE = "📝 핵심 3줄 요약"


def summary_html(lines, title=SUMMARY_TITLE):
    return (f'<p style="{CENTER}"><span style="{BODY_STYLE}"><b>{title}</b></span></p>' +
            "".join(f'<p style="{CENTER}"><span style="{BODY_STYLE}">✔ {inline(x)}</span></p>' for x in lines))


def link_spots(n_sections, links):
    """{section index: [links]}: the first link after the middle section, the second after the last one (so it
    sits above the 3-line summary, never at the very end of the post)."""
    spots = {}
    if not n_sections:
        return spots
    middle = max(0, (n_sections - 1) // 2)
    for item in links or []:
        at = middle if item.get("place") == "middle" else n_sections - 1
        spots.setdefault(at, []).append(item)
    return spots


class Builder:
    """Collects text pieces and images in reading order; neighbouring text becomes one paste."""

    def __init__(self):
        self.blocks = []

    def text(self, html_part, plain, alone=False):
        if self.blocks and self.blocks[-1]["type"] == "text" and not alone and not self.blocks[-1].get("alone"):
            self.blocks[-1]["html"] += html_part
            self.blocks[-1]["text"] += "\n" + plain
        else:
            self.blocks.append({"type": "text", "html": html_part, "text": plain, "alone": alone})

    def heading(self, text):
        self.text(GAP, "")  # 2 empty lines before (the paragraph above already ends with one)
        self.text(heading_html(text), seo.clean(text), alone=True)
        self.text(GAP, "")  # and 2 after (the new line after the heading + this one)

    def image(self, item):
        self.blocks.append({"type": "image", "path": str(item["path"]), "caption": item.get("caption", "")})
        if item.get("caption"):
            self.text(caption_html(item["caption"]), "▲ " + seo.clean(item["caption"]))

    def paragraphs(self, items):
        for p in items:
            self.text(para_html(p) + GAP, seo.clean(p) + "\n")

    def bullets(self, items, mark="✔"):
        for b in items:
            self.text(para_html(f"{mark} {b}"), f"{mark} {seo.clean(b)}")
        if items:
            self.text(GAP, "")

    def link(self, item):
        """An internal link: the reason to open it, then the post as a link card."""
        reason = "👉 " + item["reason"]
        self.text(para_html(reason), reason)
        self.blocks.append({"type": "link", "url": item["url"], "title": item.get("title", "")})
        self.text(GAP, "")


def blocks(post, images, links=()):
    """-> [{"type": "text", "html", "text"} | {"type": "image", "path", "caption"} | {"type": "link", "url", "title"}]
    in reading order. links: this blog's own related posts (links.resolve), put in the middle and lower body."""
    by_place = {}
    for item in images:
        place = item["place"]
        by_place[tuple(place) if isinstance(place, list) else place] = item
    b = Builder()
    if "top" in by_place:
        b.image(by_place["top"])
    b.paragraphs(post.get("intro", []))
    if post.get("quick_take"):
        b.text(quick_html(post["quick_take"]) + GAP, "📌 한줄 요약\n" + seo.clean(post["quick_take"]) + "\n")
    spots = link_spots(len(post.get("sections", [])), links)
    for i, sec in enumerate(post.get("sections", [])):
        b.heading(sec["heading"])
        if ("section", i) in by_place:
            b.image(by_place[("section", i)])
        b.paragraphs(sec.get("paragraphs", []))
        b.bullets(sec.get("bullets", []), "•")
        for item in spots.get(i, []):
            b.link(item)
    if post.get("summary") or "summary" in by_place:
        b.heading("핵심 3줄 요약")
        if "summary" in by_place:
            b.image(by_place["summary"])
        b.bullets(post.get("summary", []))
    b.paragraphs(post.get("outro", []))
    if "end" in by_place:
        b.image(by_place["end"])
    return b.blocks


PAGE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ --fg:#222; --sub:#777; --bg:#fff; --card:#f6f7f9; --ok:#03c75a; --warn:#e5a000; }}
@media (prefers-color-scheme: dark) {{ :root {{ --fg:#e8e8e8; --sub:#999; --bg:#16181c; --card:#22252b; }} }}
body {{ margin:0; background:var(--bg); color:var(--fg); font:16px/1.8 "Malgun Gothic","Apple SD Gothic Neo",sans-serif; }}
main {{ max-width:760px; margin:0 auto; padding:24px 16px 80px; }}
h1 {{ font-size:28px; line-height:1.4; margin:8px 0 24px; }}
img {{ max-width:100%; border-radius:8px; display:block; margin:16px auto; }}
.meta {{ background:var(--card); border-radius:12px; padding:16px 20px; margin-bottom:28px; font-size:14px; }}
.meta b {{ color:var(--ok); }} .tags span {{ display:inline-block; margin:2px 6px 2px 0; color:var(--sub); }}
.ok {{ color:var(--ok); }} .warn {{ color:var(--warn); }}
main p {{ margin:0; }}
.quote {{ text-align:center; font-size:20px; margin:36px 0 20px; padding:8px 0; }}
.card {{ display:block; border:1px solid #ddd; border-radius:8px; padding:12px 16px; margin:8px 0; color:inherit; text-decoration:none; }}
</style></head><body><main>
<div class="meta">
<div>SEO 점수 <b>{score}/100</b> · 메인 키워드 <b>{keyword}</b> · {chars}</div>
<div>{checks}</div>
<div>연관검색어: {related}</div>
<div class="tags">{tags}</div>
<div>{meta}</div>
<div>{plan}</div>
<div>{audit}</div>
</div>
<h1>{title}</h1>
{body}
</main></body></html>"""


# ---------------------------------------------------------------- story mode (연애 categories)
GRAY_SMALL = "color:#999999;font-size:13px;"
FOOTER_STYLE = "color:#999999;font-size:11px;"


def story_caption_html(text):
    return f'<p style="text-align:center;"><span style="{GRAY_SMALL}">{html.escape(text)}</span></p>'


def short_lines_html(chunk):
    """One chunk = 1-2 short lines, each its own line, then an empty line."""
    return "".join(para_html(line) for line in chunk.split("\n") if line.strip()) + GAP


def story_blocks(post, images, related_post=None, outlets=(), love=True, links=()):
    """The reference layout: photo + caption, quote/question/context opening, 4-5 sections with a quotation
    subtitle and photos (links to this blog's related posts after the middle and the last section), the 3-line
    summary, a reader question, and the image-source footer. related_post is no longer used: no
    '[함께보면 좋은 글]' at the end."""
    by_place = {}
    for item in images:
        place = item["place"]
        by_place[tuple(place) if isinstance(place, list) else place] = item
    b = Builder()

    def image(item):
        b.blocks.append({"type": "image", "path": str(item["path"]), "caption": item.get("caption", "")})
        if item.get("caption"):
            b.text(story_caption_html(item["caption"]), item["caption"])
        b.text(GAP, "")

    def chunks(items):
        for chunk in items:
            b.text(short_lines_html(chunk), chunk + "\n")

    if "top" in by_place:
        image(by_place["top"])
    chunks(post.get("intro", []))
    if post.get("quick_take"):
        b.text(quick_html(post["quick_take"]) + GAP, "📌 한줄 요약\n" + seo.clean(post["quick_take"]) + "\n")
    spots = link_spots(len(post.get("sections", [])), links)
    for i, sec in enumerate(post.get("sections", [])):
        b.text(GAP, "")  # 2 empty lines before the subtitle (the last chunk already ends with one)
        b.blocks.append({"type": "quote", "text": seo.clean(sec["heading"])})
        b.text(GAP + GAP, "\n")  # and 2 after
        if ("section", i) in by_place:
            image(by_place[("section", i)])
        paras = sec.get("paragraphs", [])
        half = (len(paras) + 1) // 2 if ("section_mid", i) in by_place else len(paras)
        chunks(paras[:half])
        if ("section_mid", i) in by_place:
            image(by_place[("section_mid", i)])
        chunks(paras[half:])
        for item in spots.get(i, []):
            b.link(item)
    if "outro" in by_place:
        b.text(GAP, "")
        image(by_place["outro"])
    if post.get("summary"):
        b.text(summary_html(post["summary"]) + GAP,
               SUMMARY_TITLE + "\n" + "\n".join("✔ " + seo.clean(x) for x in post["summary"]) + "\n")
    if post.get("question"):
        chunks([post["question"]])
    sources = ", ".join(outlets) or "각 방송사"
    rights = "모든 이미지 저작권은 방송사 각 SNS에 있습니다" if love else "모든 이미지 저작권은 각 언론사·방송사에 있습니다"
    footer = [f"본문 글 이미지 출처 : {sources}", rights,
              "무단 전재, 재배포 및 AI학습 이용 금지"]
    b.text("".join(f'<p style="{CENTER}"><span style="{FOOTER_STYLE}">{html.escape(x)}</span></p>' for x in footer),
           "\n".join(footer))
    return b.blocks


# ---------------------------------------------------------------- diary mode (일기형)
DIARY_QUICK, DIARY_SUMMARY = "📌 오늘의 한 줄", "📝 오늘의 3줄 메모"


def diary_lines(paragraph):
    """A diary paragraph -> one sentence per line (easy to read on a phone)."""
    import audit

    text = " ".join(paragraph.split())
    # keep **bold** marks whole: a sentence that ends inside one stays with the next
    out, held = [], ""
    for m in audit.SENTENCE_RE.finditer(text):
        held = (held + " " + m.group(0).strip()).strip()
        if held.count("**") % 2 == 0:
            out.append(held)
            held = ""
    return [x for x in out + [held] if x]


def diary_blocks(post, images, links=(), date=""):
    """A diary page: photo, the date, the opening, the line of the day, 4-6 scenes with a quotation subtitle and a
    photo each, links to this blog's related posts (middle and last scene), the 3-line memo, the closing words."""
    by_place = {}
    for item in images:
        place = item["place"]
        by_place[tuple(place) if isinstance(place, list) else place] = item
    b = Builder()

    def image(item):
        b.blocks.append({"type": "image", "path": str(item["path"]), "caption": item.get("caption", "")})
        if item.get("caption"):
            caption = seo.clean(item["caption"])
            b.text(story_caption_html(caption), caption)
        b.text(GAP, "")

    def paragraphs(items):
        for p in items:
            lines = diary_lines(p)
            b.text("".join(para_html(x) for x in lines) + GAP, "\n".join(seo.clean(x) for x in lines) + "\n")

    if "top" in by_place:
        image(by_place["top"])
    if date:
        b.text(para_html(f"**{date}**") + GAP, date + "\n")
    paragraphs(post.get("intro", []))
    if post.get("quick_take"):
        b.text(quick_html(post["quick_take"], DIARY_QUICK) + GAP,
               DIARY_QUICK + "\n" + seo.clean(post["quick_take"]) + "\n")
    spots = link_spots(len(post.get("sections", [])), links)
    for i, sec in enumerate(post.get("sections", [])):
        b.text(GAP, "")
        b.blocks.append({"type": "quote", "text": seo.clean(sec["heading"])})
        b.text(GAP + GAP, "\n")
        if ("section", i) in by_place:
            image(by_place[("section", i)])
        paragraphs(sec.get("paragraphs", []))
        b.bullets(sec.get("bullets", []), "✔")
        for item in spots.get(i, []):
            b.link(item)
    if "summary" in by_place:
        b.text(GAP, "")
        image(by_place["summary"])
    if post.get("summary"):
        b.text(summary_html(post["summary"], DIARY_SUMMARY) + GAP,
               DIARY_SUMMARY + "\n" + "\n".join("✔ " + seo.clean(x) for x in post["summary"]) + "\n")
    paragraphs(post.get("outro", []))
    if "end" in by_place:
        image(by_place["end"])
    return b.blocks


def plan_html(post, links=None, points=None):
    """The 2027 output: title candidates, common items, internal links, hashtags and the share line."""
    import audit

    return "<br>".join(html.escape(line.strip()) for line in audit.plan_lines(post, links, points))


def preview(post, images, result, keyword, related, dest, page_blocks=None, audit_rows=None, links=None, points=None):
    """A preview page (open it in any browser) with the post as it will look and the SEO checklist."""
    body = []
    for block in page_blocks or blocks(post, images):
        if block["type"] == "image":
            body.append(f'<img src="{html.escape(_name(block["path"]))}" alt="{html.escape(keyword)}">')
        elif block["type"] == "quote":
            body.append(f'<div class="quote">“ {html.escape(block["text"])} ”</div>')
        elif block["type"] == "link":
            body.append(f'<a class="card" href="{html.escape(block["url"])}"><b>{html.escape(block["title"] or block["url"])}'
                        f'</b><br><small>{html.escape(block["url"])}</small></a>')
        else:
            body.append(block["html"])
    checks = "<br>".join(f'<span class="{"ok" if c["ok"] else "warn"}">{"✅" if c["ok"] else "⚠️"}</span> '
                         f'{html.escape(c["name"])}: {html.escape(str(c["detail"]))}' for c in result["checks"])
    page = PAGE.format(
        title=html.escape(post["title"]), score=result["score"], keyword=html.escape(keyword),
        chars=f"공백 제외 {result['stats']['chars']:,}자 / 포함 {result['stats']['chars_with_spaces']:,}자",
        checks=checks, related=html.escape(", ".join(related[:14]) or "-"),
        tags="".join(f"<span>#{html.escape(t)}</span>" for t in post.get("tags", [])), body="\n".join(body),
        meta=html.escape(f"검색 의도: {post.get('search_intent') or '-'} · 핵심어: {post.get('primary_keyword') or keyword}"
                         f" · 보조어: {', '.join(post.get('secondary_keywords') or []) or '-'}"),
        plan=plan_html(post, links, points),
        audit="<br>".join(f'<span class="{"ok" if s == "PASS" else "warn"}">{s}</span> {html.escape(i)}: '
                          f'{html.escape(str(d))}' for s, i, d in audit_rows or []))
    dest.write_text(page, encoding="utf-8")
    return dest


def _name(path):
    return str(path).replace("\\", "/").rsplit("/", 1)[-1]
