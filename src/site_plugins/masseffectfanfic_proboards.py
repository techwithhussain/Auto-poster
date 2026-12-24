"""MassEffectFanfic Forum (ProBoards) quote/reply plugin (https://masseffectfanfic.proboards.com/post/81259/quote/8499)."""

from __future__ import annotations

import re
import time
from typing import Callable

from src.config import PostItem
from src.notifier import play_alert_sound
from src.site_plugins import SiteInfo


class MassEffectFanficProboardsPlugin:
    """Posts Google Doc tabs or Local Folder items as replies and extracts 'Link to only this post'."""

    info = SiteInfo(
        key="masseffectfanfic_proboards",
        display_name="MassEffectFanfic (ProBoards Reply)",
        login_url="https://masseffectfanfic.proboards.com/post/81259/quote/8499",
        chrome_profile_dir=r"C:\ChromeDebugMassEffectFanfic",
        default_delay=8.0,
        notes="Log in to MassEffectFanfic (ProBoards) in Chrome; posts reply & saves 'Link to only this post' URL.",
    )

    QUOTE_POST_URL = "https://masseffectfanfic.proboards.com/post/81259/quote/8499"
    BASE_URL = "https://masseffectfanfic.proboards.com"

    def _has_logout(self, page) -> bool:
        try:
            return page.locator("a:has-text('Logout'):visible, a[href*='logout']:visible").count() > 0
        except Exception:
            return False

    def _is_logged_in_and_ready(self, page) -> bool:
        try:
            if not self._has_logout(page):
                return False
            return (
                page.locator(
                    "input[type='submit'][value='Create Post']:visible, .ui-wysiwyg:visible, textarea[name='message']:visible"
                ).count()
                > 0
            )
        except Exception:
            return False

    def _goto_quote_page(self, page) -> None:
        for attempt in range(2):
            try:
                page.goto(self.QUOTE_POST_URL, wait_until="domcontentloaded", timeout=25000)
                return
            except Exception as exc:
                if "interrupted by another navigation" in str(exc) and attempt == 0:
                    time.sleep(2.0)
                    continue
                raise

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify ProBoards login on masseffectfanfic.proboards.com."""
        if "masseffectfanfic.proboards.com" in (page.url or "") and self._is_logged_in_and_ready(page):
            log("✓ Logged in to MassEffectFanfic (ProBoards)!")
            return

        self._goto_quote_page(page)
        time.sleep(1.5)
        if self._is_logged_in_and_ready(page):
            log("✓ Logged in to MassEffectFanfic (ProBoards)!")
            return

        play_alert_sound()
        log("🔐 Please log in to MassEffectFanfic (ProBoards) in Chrome (waiting up to 90s) ...")
        # Use exact text 'Login' (never href*='login', because ProBoards logout URL is login.proboards.com/logout!)
        login_link = page.locator("a:has-text('Login'):visible").first
        try:
            if login_link.is_visible():
                login_link.click()
            elif not self._has_logout(page):
                page.goto("https://login.proboards.com/", wait_until="domcontentloaded", timeout=25000)
        except Exception:
            pass

        deadline = time.monotonic() + 90.0
        while time.monotonic() < deadline:
            time.sleep(2.0)
            try:
                cur = page.url or ""
                if "masseffectfanfic.proboards.com" in cur and "/login" not in cur and self._has_logout(page):
                    time.sleep(1.5)
                    break
            except Exception:
                pass

        self._goto_quote_page(page)
        time.sleep(1.5)
        if self._is_logged_in_and_ready(page):
            log("✓ Logged in to MassEffectFanfic (ProBoards)!")
            return

        raise RuntimeError("Not logged in to MassEffectFanfic (ProBoards) — complete login in Chrome first")

    def _extract_only_this_post_url(self, page) -> str:
        """Return 'Link to only this post' (https://masseffectfanfic.proboards.com/post/<id>)."""
        cur_url = page.url or ""
        m = re.search(r"#(?:post-)?(\d+)\b", cur_url)
        if m:
            return f"{self.BASE_URL}/post/{m.group(1)}"

        # Check the last post row on the thread page (ProBoards uses id="post-<id>")
        try:
            posts = page.locator("tr.post[id^='post-'], div.post[id^='post-'], [id^='post-'].item")
            count = posts.count()
            if count > 0:
                last_id = posts.nth(count - 1).get_attribute("id") or ""
                m2 = re.search(r"post-(\d+)", last_id)
                if m2:
                    return f"{self.BASE_URL}/post/{m2.group(1)}"
        except Exception:
            pass

        return cur_url

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        page.goto(self.QUOTE_POST_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(0.8)

        # Switch to BBCode tab for clean, exact text + emoji entry (replaces pre-filled quote)
        bbcode_tab = page.locator(".ui-wysiwyg .tabs li.bbcode a").first
        if bbcode_tab.is_visible():
            bbcode_tab.click()
            time.sleep(0.3)

        body_text = f"{item.title.strip()}\n\n{item.description.strip()}" if item.title.strip() else item.description.strip()

        msg_textarea = page.locator("textarea[name='message']").first
        if msg_textarea.is_visible():
            msg_textarea.click()
            msg_textarea.fill(body_text)
        else:
            iframe_loc = page.frame_locator(".ui-wysiwyg iframe, iframe.ui-wysiwyg-iframe").first.locator("body")
            iframe_loc.click()
            iframe_loc.fill(body_text)

        time.sleep(0.4)
        log(f"  ✍ Filled post body ({len(body_text):,} chars)")

        if dry_run:
            log(f"  [DRY-RUN] ✓ Form filled: {item.title[:55]}")
            return f"DRY_RUN://{self.QUOTE_POST_URL}"

        create_btn = page.locator(
            "input[type='submit'][name='post'][value='Create Post'], "
            "input[type='submit'][value='Create Post'], "
            "button:has-text('Create Post')"
        ).first
        create_btn.wait_for(state="visible", timeout=10000)
        create_btn.click()
        log("  ⏳ Clicked Create Post — waiting for post URL ...")

        deadline = time.monotonic() + 45.0
        captcha_notified = False
        while "/quote/" in (page.url or "") and time.monotonic() < deadline:
            if not captcha_notified:
                try:
                    if page.locator("iframe[src*='recaptcha'], iframe[src*='hcaptcha']").first.is_visible():
                        captcha_notified = True
                        deadline = max(deadline, time.monotonic() + 90.0)
                        play_alert_sound()
                        log("  ⚠️ CAPTCHA visible in Chrome — solve it & click Create Post (waiting 90s) ...")
                except Exception:
                    pass
            time.sleep(0.4)

        if "/quote/" in (page.url or ""):
            for err_sel in (".ui-dialog-content", ".error", ".ui-state-error"):
                try:
                    loc = page.locator(err_sel).first
                    if loc.is_visible():
                        txt = loc.inner_text(timeout=1500).strip()
                        if txt:
                            raise RuntimeError(f"Forum error: {txt}")
                except RuntimeError:
                    raise
                except Exception:
                    pass
            raise RuntimeError("Stayed on /quote/ page — check forum validation or cooldown in Chrome")

        time.sleep(0.5)
        return self._extract_only_this_post_url(page)

