"""Posting to Naver Blog through a real browser (Microsoft Edge or Chrome, already on the PC).

Each account has its own browser profile folder. You log in to Naver once in that browser (with
'로그인 상태 유지' checked); the login stays in the profile, and from then on the app opens the same profile,
fills in Naver's SmartEditor (title, text, images, tags) and publishes, with no password stored in the app.

Naver has no public API for writing blog posts, so this drives the editor like a person would. Every step is
checked (did the text/images really appear?) and falls back to another way of doing it when needed.
"""
import os
import re
import sys
import time
from pathlib import Path

import config

if config.FROZEN and "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
    # inside the packaged program Playwright would keep its own Chromium in the temporary unpack folder (gone after
    # every run); keep it next to the settings instead, so it is downloaded only once
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(config.DATA_DIR / "browsers")

LOGIN_URL = "https://nid.naver.com/nidlogin.login?mode=form&url=https%3A%2F%2Fblog.naver.com%2FMyBlog.naver"
MY_BLOG = "https://blog.naver.com/MyBlog.naver"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0")

TITLE = ".se-documentTitle .se-text-paragraph, .se-title-text .se-text-paragraph, .se-title-text"
BODY_PARAGRAPH = ".se-component.se-text .se-text-paragraph"
IMAGE_BUTTON = "button.se-image-toolbar-button, button[data-name='image'], button[data-log='dot.img']"
POPUPS = (".se-popup-button-cancel", ".se-help-panel-close-button", "button.se-popup-close-button")
PUBLISH = "button[class*='publish_btn']"
CONFIRM = "button[class*='confirm_btn'], button[data-testid='seOnePublishBtn']"
TAG_INPUT = "#tag-input, input[class*='tag_input'], input[placeholder*='태그'], div[class*='tag_textarea']"
SAVE = "button[class*='save_btn']"
QUOTE_BUTTON = ("button.se-insert-quotation-default-toolbar-button, button[data-name='quotation'], "
                "button[data-log='dot.quot'], button.se-quotation-toolbar-button")
CATEGORY_BUTTON = ("[class*='option_category'] button, [class*='category'] button[class*='selectbox'], "
                   "button[class*='selectbox_button']")
CATEGORY_OPTION = "[class*='option_list'] li, [class*='category'] [role='option'], [class*='category'] li"
RESERVED = {"myblog.naver", "postlist.naver", "postview.naver", "prologue", "postwrite",
            "goblogwrite.naver", "blogpost.naver"}


class NeedLogin(Exception):
    pass


# ---------------------------------------------------------------- keeping the login
# A QR-code login (and an ID login without '로그인 상태 유지') gives only *session* cookies: the browser drops them
# when it closes, so the next run found the account logged out. The app therefore keeps its own copy of the
# account's Naver login cookies (encrypted on Windows) and puts them back into the browser when it opens.
LOGIN_COOKIES = ("NID_AUT", "NID_SES", "NID_JKL")
KEEP_DAYS = 30


def cookie_file(aid):
    return config.PROFILES_DIR / f"{aid}.login"


def save_cookies(aid, cookies):
    """Keep the account's naver.com cookies (only when they hold a login)."""
    import json
    import secure_store

    naver_cookies = [c for c in cookies if c.get("domain", "").lstrip(".").endswith("naver.com")]
    if not any(c["name"] == "NID_AUT" for c in naver_cookies):
        return False
    path = cookie_file(aid)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps({"saved": time.time(), "cookies": naver_cookies}, ensure_ascii=False)
    path.write_text(secure_store.encrypt(data), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return True


def load_cookies(aid):
    import json
    import secure_store

    try:
        data = json.loads(secure_store.decrypt(cookie_file(aid).read_text(encoding="utf-8")) or "{}")
    except (OSError, ValueError):
        return []
    if time.time() - data.get("saved", 0) > KEEP_DAYS * 86400:
        return []
    now = time.time()
    out = []
    for c in data.get("cookies", []):
        if c.get("expires", -1) not in (-1, None) and c["expires"] < now:
            continue  # expired
        c = {k: c[k] for k in ("name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite") if k in c}
        if c.get("expires") in (None, -1) or c.get("expires", 0) < 0:
            c.pop("expires", None)  # a session cookie stays a session cookie: added back on every start
        out.append(c)
    return out


def forget_cookies(aid):
    try:
        cookie_file(aid).unlink()
    except OSError:
        pass


class EditorError(Exception):
    pass


def _browser_kwargs(aid, headless):
    common = config.load_common()
    profile = config.profile_dir(aid)
    profile.mkdir(parents=True, exist_ok=True)
    kwargs = {
        "user_data_dir": str(profile), "headless": headless, "locale": "ko-KR", "timezone_id": "Asia/Seoul",
        "args": ["--disable-blink-features=AutomationControlled", "--no-first-run", "--no-default-browser-check",
                 "--window-size=1320,960"],
        "ignore_default_args": ["--enable-automation"],
        "viewport": {"width": 1280, "height": 900} if headless else None,
    }
    if headless:
        kwargs["user_agent"] = UA
    exe = os.environ.get("NAVER_BROWSER_PATH")
    if exe:
        kwargs["executable_path"] = exe
    else:
        kwargs["channel"] = common.get("BROWSER") or default_browser()
    return kwargs


def default_browser():
    return "msedge" if sys.platform == "win32" else "chrome"


def browser_order(first):
    """Browsers to try: the chosen one, the other installed ones, then Playwright's own Chromium (None)."""
    order = [first] + [c for c in ("msedge", "chrome") if c != first] + [None]
    return [c if c != "chromium" else None for c in dict.fromkeys(order)]


def has_display():
    return sys.platform == "win32" or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def install_chromium():
    """Download Playwright's own Chromium (for PCs with neither Edge nor Chrome, e.g. many Linux systems)."""
    import subprocess

    from playwright._impl._driver import compute_driver_executable, get_driver_env

    print("🌐 Edge/Chrome이 없어서 글쓰기용 브라우저(Chromium)를 한 번 받아요 (약 150MB, 몇 분)...")
    driver = compute_driver_executable()
    cmd = list(driver) if isinstance(driver, (list, tuple)) else [str(driver)]
    result = subprocess.run(cmd + ["install", "chromium"], env=get_driver_env(), capture_output=True, text=True)
    if result.returncode != 0:
        raise EditorError("브라우저를 받지 못했어요: " + (result.stderr or result.stdout)[-300:])
    print("✔ 브라우저 준비 완료")


class Session:
    """A browser on the account's own profile. Use as: with Session("a") as s: ..."""

    def __init__(self, aid, headless=None):
        self.aid = aid
        if headless is None:
            headless = config.load_common().get("SHOW_BROWSER", "1") != "1"
        self.headless = headless
        self.pw = self.ctx = self.page = None

    def __enter__(self):
        from playwright.sync_api import Error, sync_playwright

        self.pw = sync_playwright().start()
        kwargs = _browser_kwargs(self.aid, self.headless)
        tried = []
        if not has_display():
            kwargs["headless"] = True  # Linux without a desktop (server): run the browser hidden
        channels = browser_order(kwargs.pop("channel")) if "channel" in kwargs else [None]
        installed = False
        while not self.ctx:
            for channel in channels:
                args = dict(kwargs, channel=channel) if channel else kwargs
                try:
                    self.ctx = self.pw.chromium.launch_persistent_context(**args)
                    break
                except Error as e:
                    tried.append(f"{channel or 'chromium'}: {str(e).splitlines()[0][:160]}")
                    if "user data directory is already in use" in str(e).lower() or "processsingleton" in str(e).lower():
                        self.pw.stop()
                        raise EditorError("이 계정의 브라우저가 이미 열려 있어요. 열린 창을 닫고 다시 해 주세요.")
            if self.ctx or installed or os.environ.get("NAVER_BROWSER_PATH"):
                break
            install_chromium()  # nothing found: get Playwright's own Chromium once, then try it
            installed, channels = True, [None]
        if not self.ctx:
            self.pw.stop()
            raise EditorError("브라우저(Edge/Chrome/Chromium)를 열지 못했어요: " + " / ".join(tried))
        try:
            self.ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin="https://blog.naver.com")
        except Error:
            pass
        self.ctx.set_default_timeout(20000)
        self.restore_login()
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        return self

    def restore_login(self):
        """Put the saved login back when the browser profile lost it (QR login = session cookies only)."""
        if self.has_login_cookie():
            return False
        cookies = load_cookies(self.aid)
        if not cookies:
            return False
        try:
            self.ctx.add_cookies(cookies)
        except Exception as e:
            print(f"   (저장해 둔 로그인을 되살리지 못했어요: {str(e)[:80]})")
            return False
        return self.has_login_cookie()

    def remember_login(self):
        try:
            return save_cookies(self.aid, self.ctx.cookies())
        except Exception:
            return False

    def __exit__(self, *exc):
        try:
            if self.ctx and self.has_login_cookie():
                self.remember_login()  # Naver renews its cookies while we use it: keep the newest ones
        except Exception:
            pass
        try:
            if self.ctx:
                self.ctx.close()
        except Exception:
            pass
        try:
            if self.pw:
                self.pw.stop()
        except Exception:
            pass

    def has_login_cookie(self):
        try:
            return any(c["name"] == "NID_AUT" for c in self.ctx.cookies(["https://www.naver.com"]))
        except Exception:
            return False

    def blog_id(self):
        """The logged-in user's blog id (blog.naver.com/<id>); NeedLogin if not logged in."""
        self.page.goto(MY_BLOG, wait_until="domcontentloaded", timeout=45000)
        for _ in range(20):
            url = self.page.url
            if "nid.naver.com" in url:
                forget_cookies(self.aid)  # the saved login no longer works
                raise NeedLogin("네이버 로그인이 필요해요")
            match = re.search(r"blog\.naver\.com/([A-Za-z0-9_-]{3,})(?:[/?#]|$)", url)
            if match and match.group(1).lower() not in RESERVED:
                return match.group(1)
            match = re.search(r"blogId=([A-Za-z0-9_-]{3,})", url)
            if match:
                return match.group(1)
            self.page.wait_for_timeout(500)
        try:
            match = re.search(r"""blogId\s*[=:]\s*['"]([A-Za-z0-9_-]{3,})['"]""", self.page.content())
        except Exception:
            match = None
        if match:
            return match.group(1)
        if not self.has_login_cookie():
            raise NeedLogin("네이버 로그인이 필요해요")
        raise EditorError(f"블로그 주소를 찾지 못했어요 ({self.page.url})")


# ---------------------------------------------------------------- login
def login(aid, timeout=900, cancel=None):
    """Open the account's browser on Naver's login page and wait until the user has logged in.
    Returns the blog id, or None if the window was closed / time ran out."""
    from playwright.sync_api import Error

    print("🔑 브라우저에서 네이버에 로그인하세요. 아이디 로그인이면 '로그인 상태 유지'를 체크하세요. "
          "QR코드 로그인도 앱이 로그인을 따로 저장해 둬서 유지돼요. 로그인하면 창이 저절로 닫힙니다.")
    try:
        with Session(aid, headless=False) as s:
            s.page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45000)
            keep_login_checked(s.page)
            deadline = time.time() + timeout
            while time.time() < deadline and not (cancel and cancel.is_set()):
                try:
                    if s.page.is_closed():
                        break
                    if s.has_login_cookie() and "nid.naver.com" not in s.page.url:
                        s.page.wait_for_timeout(1500)
                        blog = s.blog_id()
                        s.remember_login()
                        print(f"✔ 로그인 완료: blog.naver.com/{blog} (로그인 저장됨)")
                        return blog
                    s.page.wait_for_timeout(1000)
                except NeedLogin:
                    s.page.wait_for_timeout(1000)
                except Error:
                    break  # the user closed the browser
    except Error:
        pass
    # the window was closed: check the saved profile once more
    try:
        return check(aid)
    except (NeedLogin, EditorError):
        return None


def keep_login_checked(page):
    """Tick '로그인 상태 유지' on Naver's login form (if it is there and not ticked yet)."""
    try:
        page.wait_for_timeout(800)
        page.evaluate("""() => {
            const box = document.querySelector('#keep, input[name="nvlong"], #nvlong');
            if (box && !box.checked) {
                const label = document.querySelector('label[for="' + box.id + '"]');
                (label || box).click();
                if (!box.checked) { box.checked = true; box.value = 'on'; }
            }
        }""")
    except Exception:
        pass


def check(aid):
    """Is this account still logged in? -> blog id (NeedLogin if not)."""
    with Session(aid, headless=True) as s:
        return s.blog_id()


# ---------------------------------------------------------------- the editor
class Editor:
    def __init__(self, page, shot_dir=None):
        self.page = page
        self.frame = None
        self.shot_dir = shot_dir

    def wait_ready(self, timeout=60):
        """Find the SmartEditor (top page or an inner frame)."""
        end = time.time() + timeout
        while time.time() < end:
            if "nid.naver.com" in self.page.url:
                raise NeedLogin("네이버 로그인이 풀렸어요")
            for frame in self.page.frames:
                try:
                    if frame.query_selector(".se-documentTitle, .se-title-text"):
                        self.frame = frame
                        self.page.wait_for_timeout(1500)
                        return frame
                except Exception:
                    continue
            self.page.wait_for_timeout(500)
        raise EditorError("글쓰기 화면이 열리지 않았어요")

    def click_if_visible(self, selector):
        loc = self.frame.locator(selector)
        try:
            if loc.count() and loc.first.is_visible():
                loc.first.click(timeout=3000)
                self.page.wait_for_timeout(500)
                return True
        except Exception:
            pass
        return False

    def dismiss_popups(self):
        for _ in range(2):
            for sel in POPUPS:  # '작성 중인 글이 있습니다' -> 취소 (start fresh), help panel -> close
                self.click_if_visible(sel)

    def text_of(self, selector):
        try:
            return self.frame.locator(selector).first.inner_text(timeout=3000)
        except Exception:
            return ""

    def body_chars(self):
        return self.frame.evaluate("""() => { let n = 0;
            document.querySelectorAll('.se-component').forEach(c => {
              if (c.classList.contains('se-documentTitle') || c.closest('.se-documentTitle')) return;
              if (c.querySelector('.se-component')) return;
              n += (c.innerText || '').replace(/\\s/g, '').length; });
            return n; }""")

    # ----- title
    def set_title(self, title):
        squash = lambda s: re.sub(r"\s", "", s)
        self.frame.locator(TITLE).first.click()
        self.page.keyboard.insert_text(title)
        self.page.wait_for_timeout(400)
        now = squash(self.text_of(".se-documentTitle, .se-title-text"))
        if squash(title)[:12] in now:
            return
        if now:  # something odd got in: clear the title and type it
            self.page.keyboard.press("Control+A")
            self.page.keyboard.press("Backspace")
        self.page.keyboard.type(title, delay=25)
        if squash(title)[:12] not in squash(self.text_of(".se-documentTitle, .se-title-text")):
            raise EditorError("제목을 넣지 못했어요")

    def start_body(self):
        body = self.frame.locator(BODY_PARAGRAPH)
        if body.count():
            body.first.click()
        else:
            self.page.keyboard.press("Enter")  # from the title down into the body
        self.page.wait_for_timeout(300)

    # ----- text
    def _paste_clipboard(self, html, text):
        self.page.bring_to_front()
        self.frame.evaluate("""async ([h, t]) => { await navigator.clipboard.write([new ClipboardItem({
            'text/html': new Blob([h], {type: 'text/html'}), 'text/plain': new Blob([t], {type: 'text/plain'})})]); }""",
                            [html, text])
        self.page.keyboard.press("Control+V")

    def _paste_event(self, html, text):
        handled = self.frame.evaluate("""([h, t]) => {
            const sel = window.getSelection(); const node = sel && sel.anchorNode;
            const target = node ? (node.nodeType === 1 ? node : node.parentElement) : document.activeElement;
            const dt = new DataTransfer(); dt.setData('text/html', h); dt.setData('text/plain', t);
            const ev = new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true});
            target.dispatchEvent(ev); return ev.defaultPrevented; }""", [html, text])
        if not handled:
            raise EditorError("paste event not handled")

    def _type_lines(self, html, text):
        lines = text.split("\n")
        for i, line in enumerate(lines):
            if line.strip():
                self.page.keyboard.insert_text(line)
            if i < len(lines) - 1:
                self.page.keyboard.press("Enter")
        self.page.keyboard.press("Enter")

    def _grew(self, before, expected, wait=4.0):
        end = time.time() + wait
        while True:
            grown = self.body_chars() - before
            if grown >= expected * 0.5 or time.time() > end:
                return grown
            self.page.wait_for_timeout(250)

    def add_text(self, html, text):
        if not text.strip():  # only empty lines: just press Enter that many times
            for _ in range(max(1, html.count("<p"))):
                self.page.keyboard.press("Enter")
            return "blank-lines"
        expected = max(1, len(re.sub(r"\s", "", text)))
        for name, method in (("clipboard", self._paste_clipboard), ("paste-event", self._paste_event),
                             ("typing", self._type_lines)):
            before = self.body_chars()
            try:
                method(html, text)
            except Exception:
                continue
            grown = self._grew(before, expected)
            if grown > 0:
                if grown < expected * 0.5:
                    print(f"   ⚠ 본문 일부만 들어갔을 수 있어요 ({grown}/{expected}자)")
                return name
        raise EditorError("본문을 넣지 못했어요")

    # ----- images
    CARET_AFTER_IMAGE = """() => {
        const sel = window.getSelection(); if (!sel || !sel.anchorNode) return false;
        const el = sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement;
        const comp = el && el.closest('.se-component');
        if (!comp || !comp.classList.contains('se-text')) return false;
        const imgs = document.querySelectorAll('.se-component.se-image, .se-component.se-imageGroup');
        if (!imgs.length) return true;
        return !!(imgs[imgs.length - 1].compareDocumentPosition(comp) & Node.DOCUMENT_POSITION_FOLLOWING); }"""

    MARK_AFTER_IMAGE = """() => {
        document.querySelectorAll('[data-nba-next]').forEach(e => e.removeAttribute('data-nba-next'));
        const imgs = document.querySelectorAll('.se-component.se-image, .se-component.se-imageGroup'); const last = imgs[imgs.length - 1];
        let n = last && last.nextElementSibling;
        while (n && !(n.classList && n.classList.contains('se-component'))) n = n.nextElementSibling;
        const p = n && n.classList.contains('se-text') && n.querySelector('.se-text-paragraph');
        if (p) { p.setAttribute('data-nba-next', '1'); return true; } return false; }"""

    IMAGE_COMPONENTS = ".se-component.se-image, .se-component.se-imageGroup, .se-component[class*='se-image']"

    def image_count(self):
        return self.frame.evaluate("(s) => document.querySelectorAll(s).length", self.IMAGE_COMPONENTS)

    def _wait_image(self, before, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if self.image_count() > before:
                return True
            self.page.wait_for_timeout(400)
        return False

    def _upload_chooser(self, path):
        button = self.frame.locator(IMAGE_BUTTON).first
        with self.page.expect_file_chooser(timeout=8000) as chooser:
            button.click(timeout=5000)
        chooser.value.set_files(str(path))

    def _upload_input(self, path):
        for frame in [self.frame] + [f for f in self.page.frames if f is not self.frame]:
            inputs = frame.locator("input[type=file]")
            if inputs.count():
                inputs.last.set_input_files(str(path))
                return
        raise EditorError("no file input")

    def _file_js(self, path, event):
        import base64
        import mimetypes

        data = base64.b64encode(Path(path).read_bytes()).decode()
        kind = mimetypes.guess_type(str(path))[0] or "image/jpeg"
        self.frame.evaluate("""([data, name, kind, event]) => {
            const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
            const file = new File([bytes], name, {type: kind});
            const dt = new DataTransfer(); dt.items.add(file);
            const sel = window.getSelection(); const node = sel && sel.anchorNode;
            const target = (node ? (node.nodeType === 1 ? node : node.parentElement) : null)
                || document.querySelector('.se-content') || document.body;
            if (event === 'paste') {
                target.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
            } else {
                for (const type of ['dragenter', 'dragover', 'drop'])
                    target.dispatchEvent(new DragEvent(type, {dataTransfer: dt, bubbles: true, cancelable: true}));
            }}""", [data, Path(path).name, kind, event])

    def add_image(self, path):
        """Upload one photo where the cursor is. Tries the photo button, the editor's file input, pasting the
        photo and dropping it, until a photo really appears in the post."""
        before = self.image_count()
        tried = []
        for name, method, wait in (("사진 버튼", self._upload_chooser, 40), ("파일 입력칸", self._upload_input, 30),
                                   ("붙여넣기", lambda p: self._file_js(p, "paste"), 25),
                                   ("끌어놓기", lambda p: self._file_js(p, "drop"), 25)):
            try:
                method(path)
            except Exception as e:
                tried.append(f"{name}: {str(e).splitlines()[0][:50]}")
                continue
            if self._wait_image(before, wait):
                self.page.wait_for_timeout(1200)
                self.caret_below_image()
                return name
            tried.append(f"{name}: 사진이 나타나지 않음")
            self.dismiss_popups()
        if self.shot_dir:
            try:
                self.page.screenshot(path=str(Path(self.shot_dir) / "image_error.png"))
                print(f"   (사진 오류 화면 저장: {Path(self.shot_dir) / 'image_error.png'})")
            except Exception:
                pass
        raise EditorError("사진이 올라가지 않았어요 — " + " / ".join(tried))

    # ----- quotation subtitle and link card
    CARET_AFTER = """(sel_) => {
        const sel = window.getSelection(); if (!sel || !sel.anchorNode) return false;
        const el = sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement;
        const comp = el && el.closest('.se-component');
        if (!comp || !comp.classList.contains('se-text')) return false;
        const all = document.querySelectorAll(sel_); if (!all.length) return true;
        return !!(all[all.length - 1].compareDocumentPosition(comp) & Node.DOCUMENT_POSITION_FOLLOWING); }"""

    def caret_after(self, selector):
        """Cursor into a text line below the last `selector` component (adds one if needed)."""
        for keys in ([], ["ArrowDown"], ["ArrowDown"], ["End", "Enter"]):
            for key in keys:
                self.page.keyboard.press(key)
            if self.frame.evaluate(self.CARET_AFTER, selector):
                return True
        return False

    MARK_AFTER = """(sel_) => {
        document.querySelectorAll('[data-nba-next]').forEach(e => e.removeAttribute('data-nba-next'));
        const all = document.querySelectorAll(sel_); const last = all[all.length - 1];
        let n = last && last.nextElementSibling;
        while (n && !(n.classList && n.classList.contains('se-component'))) n = n.nextElementSibling;
        const p = n && n.classList.contains('se-text') && n.querySelector('.se-text-paragraph');
        if (p) { p.setAttribute('data-nba-next', '1'); return true; } return false; }"""

    def leave_quote(self):
        """After typing a quotation subtitle: get the cursor into a text line below it. Tries the line below
        (clicking it), the arrow keys (quote text -> source line -> below), then Enter for a new line."""
        sel = ".se-component.se-quotation"
        if self.frame.evaluate(self.CARET_AFTER, sel):
            return True
        if self.frame.evaluate(self.MARK_AFTER, sel):
            try:
                self.frame.locator("[data-nba-next]").first.click(timeout=3000)
                self.page.keyboard.press("End")
                if self.frame.evaluate(self.CARET_AFTER, sel):
                    return True
            except Exception:
                pass
        for keys in (["ArrowDown"], ["ArrowDown"], ["ArrowDown"], ["End", "Enter"], ["ArrowDown"]):
            for key in keys:
                self.page.keyboard.press(key)
            self.page.wait_for_timeout(150)
            if self.frame.evaluate(self.CARET_AFTER, sel):
                return True
        if self.frame.evaluate(self.MARK_AFTER, sel):  # Enter may have made the line below
            try:
                self.frame.locator("[data-nba-next]").first.click(timeout=3000)
                return self.frame.evaluate(self.CARET_AFTER, sel)
            except Exception:
                pass
        return False

    def count(self, selector):
        return self.frame.evaluate("(s) => document.querySelectorAll(s).length", selector)

    def add_quote(self, text):
        """A subtitle in Naver's quotation component (“ ”); falls back to a centered bold line."""
        before = self.count(".se-component.se-quotation")
        try:
            button = self.frame.locator(QUOTE_BUTTON)
            if button.count():
                button.first.click(timeout=3000)
            else:
                self.page.keyboard.press("Control+Alt+Q")
            end = time.time() + 5
            while self.count(".se-component.se-quotation") <= before and time.time() < end:
                self.page.wait_for_timeout(200)
            if self.count(".se-component.se-quotation") > before:
                self.page.wait_for_timeout(300)
                self.page.keyboard.insert_text(text)
                if not self.leave_quote():
                    print("   ⚠ 인용구 다음 줄로 커서를 옮기지 못했어요")
                return "quote"
        except Exception:
            pass
        html_ = f'<p style="text-align:center;"><span style="font-size:24px;"><b>“ {text} ”</b></span></p>'
        self.add_text(html_, f"“ {text} ”")
        return "quote-fallback"

    def add_link(self, url):
        """Paste a link alone on a line: SmartEditor turns it into a link card (falls back to the plain link)."""
        before = self.count(".se-component.se-oglink")
        try:
            self.page.bring_to_front()
            self.frame.evaluate("""async (u) => { await navigator.clipboard.write([new ClipboardItem({
                'text/plain': new Blob([u], {type: 'text/plain'})})]); }""", url)
            self.page.keyboard.press("Control+V")
        except Exception:
            self.page.keyboard.insert_text(url)
        end = time.time() + 8
        while self.count(".se-component.se-oglink") <= before and time.time() < end:
            self.page.wait_for_timeout(300)
        if self.count(".se-component.se-oglink") > before:
            self.caret_after(".se-component.se-oglink")
            return "card"
        self.page.keyboard.press("Enter")
        return "plain-link"

    def center_all(self):
        """Make sure the body is centered: if the pasted alignment didn't stick, select everything and use the
        editor's own center-align button."""
        js = """() => { const ps = [...document.querySelectorAll('.se-component.se-text .se-text-paragraph')]
            .filter(p => p.innerText.trim());
            const c = ps.filter(p => p.className.includes('align-center') || getComputedStyle(p).textAlign === 'center');
            return [c.length, ps.length]; }"""
        centered, total = self.frame.evaluate(js)
        if not total or centered >= total * 0.8:
            return True
        try:
            self.frame.locator(BODY_PARAGRAPH).last.click()
            self.page.keyboard.press("Control+A")
            opener = self.frame.locator("button.se-align-left-toolbar-button, button[data-name*='align'], "
                                        "button[class*='se-align'][class*='toolbar-button']")
            if opener.count():
                opener.first.click(timeout=3000)
            option = self.frame.locator("button.se-toolbar-option-align-center-button, "
                                        "button[data-value='center'], button[class*='align-center']")
            option.first.click(timeout=3000)
            self.page.keyboard.press("End")
        except Exception as e:
            print(f"   ⚠ 가운데 정렬 버튼을 찾지 못했어요 ({str(e).splitlines()[0][:60]})")
        centered, total = self.frame.evaluate(js)
        print(f"   가운데 정렬: {centered}/{total}줄")
        return centered >= total * 0.8

    def caret_below_image(self):
        """Put the cursor in a text line below the image just added, so the next text goes after it."""
        if self.frame.evaluate(self.CARET_AFTER_IMAGE):
            return
        if self.frame.evaluate(self.MARK_AFTER_IMAGE):
            self.frame.locator("[data-nba-next]").first.click()
            self.page.keyboard.press("End")
            if self.frame.evaluate(self.CARET_AFTER_IMAGE):
                return
        self.page.keyboard.press("ArrowRight")
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(300)
        if not self.frame.evaluate(self.CARET_AFTER_IMAGE):
            print("   ⚠ 사진 다음 줄로 커서를 옮기지 못했어요 (글 순서를 확인해 주세요)")

    # ----- finishing
    def choose_category(self, pick):
        """Open the category list in the publish panel and click the one `pick(names)` returns."""
        try:
            button = self.frame.locator(CATEGORY_BUTTON)
            if not button.count():
                print("   ⚠ 카테고리 선택칸을 찾지 못했어요 — 기본 카테고리로 올려요")
                return None
            button.first.click(timeout=3000)
            self.page.wait_for_timeout(600)
            options = self.frame.locator(CATEGORY_OPTION)
            names = [re.sub(r"\s+", " ", t).strip() for t in options.all_inner_texts()]
            choice = pick([n for n in names if n])
            if not choice:
                self.page.keyboard.press("Escape")
                return None
            for i, name in enumerate(names):
                if name == choice:
                    options.nth(i).click(timeout=3000)
                    self.page.wait_for_timeout(400)
                    print(f"   📁 카테고리 선택됨: {choice}")
                    return choice
        except Exception as e:
            print(f"   ⚠ 카테고리를 고르지 못했어요 ({str(e).splitlines()[0][:80]}) — 기본 카테고리로 올려요")
        return None

    def publish(self, tags, pick_category=None):
        """Click 발행, choose the category, add tags, confirm. Returns the new post's URL."""
        self.dismiss_popups()
        button = self.frame.locator(PUBLISH)
        if not button.count():
            button = self.frame.get_by_role("button", name="발행", exact=True)
        button.first.click()
        confirm = self.frame.locator(CONFIRM)
        try:
            confirm.first.wait_for(state="visible", timeout=10000)
        except Exception:
            confirm = self.frame.locator("[class*='layer_publish'] button, [class*='publish_layer'] button").filter(
                has_text="발행")
        if pick_category:
            self.choose_category(pick_category)
        tag_box = self.frame.locator(TAG_INPUT)
        if tags and tag_box.count():
            try:
                tag_box.first.click(timeout=3000)
                for tag in tags[:10]:
                    self.page.keyboard.insert_text(tag)
                    self.page.keyboard.press("Enter")
                    self.page.wait_for_timeout(250)
            except Exception as e:
                print(f"   ⚠ 태그를 넣지 못했어요 ({str(e).splitlines()[0][:80]})")
        start_url = self.page.url
        confirm.last.click()
        end = time.time() + 60
        while time.time() < end:
            url = self.page.url
            if url != start_url and "postwrite" not in url.lower() and "redirect=write" not in url.lower():
                return url
            self.page.wait_for_timeout(500)
        raise EditorError("발행 후 글 주소로 넘어가지 않았어요 (발행됐는지 블로그에서 확인해 주세요)")

    def save_draft(self):
        button = self.frame.locator(SAVE)
        if not button.count():
            button = self.frame.get_by_role("button", name="저장", exact=True)
        button.first.click()
        self.page.wait_for_timeout(3000)


def log_no(url):
    match = re.search(r"logNo=(\d+)", url or "") or re.search(r"/(\d{9,})", url or "")
    return match.group(1) if match else ""


def fill(editor, title, blocks):
    """Title, then the text and images in order. Returns (text_methods_used, images_added)."""
    editor.dismiss_popups()
    editor.set_title(title)
    editor.start_body()
    methods, n_images = set(), 0
    for i, block in enumerate(blocks, 1):
        if block["type"] == "image":
            try:
                how = editor.add_image(block["path"])
                n_images += 1
                print(f"   🖼 사진 {n_images}장 올림 ({how})")
            except Exception as e:
                print(f"   ⚠ 사진을 못 올렸어요: {str(e).splitlines()[0][:100]}")
        elif block["type"] == "quote":
            methods.add(editor.add_quote(block["text"]))
        elif block["type"] == "link":
            methods.add(editor.add_link(block["url"]))
        else:
            methods.add(editor.add_text(block["html"], block["text"]))
            if block.get("alone"):  # a heading: the following text starts on its own new line
                editor.page.keyboard.press("End")
                editor.page.keyboard.press("Enter")
    try:
        editor.center_all()
    except Exception:
        pass
    return methods, n_images


def post(aid, title, blocks, tags, publish=True, write_url=None, headless=None, shot_dir=None, pick_category=None):
    """Write one post with the account's saved login. Returns {"url", "log_no", "draft", "blog_id"}."""
    with Session(aid, headless=headless) as s:
        try:
            blog = "test"
            if not write_url:
                blog = s.blog_id()  # also confirms the login
                if blog != config.load_account(aid).get("BLOG_ID"):
                    config.save_account(aid, {"BLOG_ID": blog})
            url = write_url or f"https://blog.naver.com/{blog}/postwrite"
            print(f"🌐 글쓰기 화면 여는 중: {url}")
            s.page.goto(url, wait_until="domcontentloaded", timeout=60000)
            editor = Editor(s.page, shot_dir)
            editor.wait_ready()
            methods, n_images = fill(editor, title, blocks)
            print(f"   본문 입력 방식: {', '.join(sorted(methods)) or '-'} · 사진 {n_images}장")
            if publish:
                print("📤 발행 중...")
                url = editor.publish(tags, pick_category)
                return {"url": url, "log_no": log_no(url), "draft": False, "blog_id": blog, "images": n_images}
            editor.save_draft()
            print("💾 임시저장했어요. 네이버 블로그 글쓰기 → 임시저장 글에서 확인 후 발행하세요.")
            return {"url": "", "log_no": "", "draft": True, "blog_id": blog, "images": n_images}
        except Exception:
            if shot_dir:
                try:
                    shot_dir.mkdir(parents=True, exist_ok=True)
                    s.page.screenshot(path=str(shot_dir / "error.png"), full_page=False)
                    print(f"   (오류 화면을 저장했어요: {shot_dir / 'error.png'})")
                except Exception:
                    pass
            raise



def browser_news_links(query, limit=10):
    """Last resort when the plain requests found no articles: search Naver News in a hidden browser (the same
    Edge/Chrome the app posts with), like a person would, and collect the article links."""
    from playwright.sync_api import Error, sync_playwright
    from urllib.parse import quote

    channel = config.load_common().get("BROWSER") or default_browser()
    links = []
    try:
        with sync_playwright() as pw:
            browser = None
            if os.environ.get("NAVER_BROWSER_PATH"):
                browser = pw.chromium.launch(headless=True, executable_path=os.environ["NAVER_BROWSER_PATH"])
            for ch in browser_order(channel):
                if browser:
                    break
                try:
                    browser = pw.chromium.launch(headless=True, **({"channel": ch} if ch else {}))
                except Error:
                    continue
            if not browser:
                raise EditorError("브라우저를 찾지 못했어요")
            page = browser.new_page(user_agent=UA, locale="ko-KR")
            for url in (f"https://search.naver.com/search.naver?where=news&sort=1&query={quote(query)}",
                        f"https://search.daum.net/search?w=news&sort=recency&q={quote(query)}"):
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(1500)
                    hrefs = page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)")
                except Error:
                    continue
                for h in hrefs:
                    if re.search(r"n\.news\.naver\.com/(?:mnews/)?article/\d+/\d+|v\.daum\.net/v/\d{10,}|"
                                 r"entertain\.naver\.com/(?:now/)?article/\d+/\d+", h):
                        links.append(h.split("?")[0])
                if len(set(links)) >= limit:
                    break
            browser.close()
    except Exception as e:
        print(f"   (브라우저로 기사 찾기 실패: {str(e).splitlines()[0][:80]})")
    links = list(dict.fromkeys(links))[:limit]
    print(f"   브라우저로 찾은 기사 {len(links)}개")
    return links


_found_articles = {}


def find_articles(query, limit=10):
    """News article links: quick web requests first, the hidden browser if those found nothing.
    Remembered per query, so the article text and the photos use the same search."""
    import keywords

    if query in _found_articles:
        return _found_articles[query][:limit]
    links = keywords.news_article_links(query, limit)
    if len(links) < 3:
        links = list(dict.fromkeys(links + browser_news_links(query, limit)))[:limit]
    _found_articles[query] = links
    return links
