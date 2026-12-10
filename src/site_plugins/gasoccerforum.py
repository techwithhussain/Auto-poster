"""GA Soccer Forum (ProBoards) plugin (https://gasoccerforum.com/thread/new/1)."""

from __future__ import annotations

import os
import random
import re
import time
from typing import Callable

from src.config import PostItem
from src.notifier import play_alert_sound
from src.site_plugins import SiteInfo


_FIRST_WORDS = ("Alex", "Ryan", "Sam", "Chris", "Jordan", "Liam", "Noah", "Dylan")
_SECOND_WORDS = ("Miller", "Clark", "Brooks", "Hayes", "Reed", "Cole", "Ward", "Lane")


def _two_words_no_space(text: str = "") -> str:
    """Return 2 words joined without spaces (from text if available, else random)."""
    words = [w for w in re.findall(r"[A-Za-z]+", text or "") if len(w) >= 2]
    if len(words) >= 2:
        return f"{words[0]}{words[1]}"[:100]
    return f"{random.choice(_FIRST_WORDS)}{random.choice(_SECOND_WORDS)}"


class ProBoardsForumPlugin:
    """Reusable base plugin for ProBoards forums via Chrome CDP."""

    info: SiteInfo
    NEW_THREAD_URL: str
    GUEST_MODE: bool = False

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify ProBoards login; wait for user to log in manually if needed."""
        page.goto(self.NEW_THREAD_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)

        if page.locator("input[name='subject']").first.is_visible():
            log(f"✓ Logged in to {self.info.display_name}!")
            return

        log(f"⚠️  Not logged in on {self.info.display_name}. Chrome mein top-right 'Login' se sign in karo (waiting 45s) ...")
        page.goto(self.info.login_url, wait_until="domcontentloaded", timeout=25000)
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            time.sleep(2)
            try:
                if page.locator("a[href*='logout']").first.is_visible():
                    break
            except Exception:
                pass

        page.goto(self.NEW_THREAD_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)
        if not page.locator("input[name='subject']").first.is_visible():
            raise RuntimeError(f"Not logged in to {self.info.display_name} — please log in inside Chrome first")

        log(f"✓ Logged in to {self.info.display_name}!")

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        page.goto(self.NEW_THREAD_URL, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

        subject_input = page.locator("input[name='subject']").first
        guest_visible = False
        try:
            guest_visible = page.locator("input[name='created_by_guest_name']").first.is_visible()
        except Exception:
            pass
        if not subject_input.is_visible() or (not self.GUEST_MODE and guest_visible):
            self.ensure_logged_in(page, log)
            page.goto(self.NEW_THREAD_URL, wait_until="domcontentloaded", timeout=30000)
            time.sleep(2)

        # Fill Guest Name if guest posting is enabled (same title as subject, respecting maxlength)
        if self.GUEST_MODE:
            guest_input = page.locator("input[name='created_by_guest_name']").first
            if guest_input.is_visible():
                max_len = 100
                try:
                    ml_attr = guest_input.get_attribute("maxlength")
                    if ml_attr and ml_attr.isdigit() and int(ml_attr) > 0:
                        max_len = int(ml_attr)
                except Exception:
                    pass
                guest_name = item.title.strip()[:max_len] or _two_words_no_space()
                guest_input.click()
                guest_input.fill(guest_name)
                time.sleep(0.2)
                log(f"  Filled Guest Name: {guest_name}")

        # Fill Subject (ProBoards subject max length is 100 chars)
        subject_text = item.title.strip()[:100]
        subject_input = page.locator("input[name='subject']").first
        subject_input.wait_for(state="visible", timeout=15000)
        subject_input.click()
        subject_input.fill(subject_text)
        time.sleep(0.3)

        # Switch to BBCode tab for reliable plain-text / exact content entry
        bbcode_tab = page.locator(".ui-wysiwyg .tabs li.bbcode a").first
        if bbcode_tab.is_visible():
            bbcode_tab.click()
            time.sleep(0.4)

        msg_textarea = page.locator("textarea[name='message']").first
        if msg_textarea.is_visible():
            msg_textarea.click()
            msg_textarea.fill(item.description)
        else:
            # Fallback: Preview WYSIWYG iframe
            iframe_loc = page.frame_locator(".ui-wysiwyg iframe, iframe.ui-wysiwyg-iframe").first.locator("body")
            iframe_loc.click()
            iframe_loc.fill(item.description)

        time.sleep(0.5)
        log(f"  Filled Subject ({len(subject_text)} chars) + {len(item.description):,} chars content")

        if dry_run:
            log(f"  [DRY-RUN] ✓ Form filled: {subject_text[:55]}")
            return f"DRY_RUN://{self.NEW_THREAD_URL}"

        create_btn = page.locator("input[type='submit'][name='post'][value='Create Thread']").first
        create_btn.wait_for(state="visible", timeout=10000)
        create_btn.click()
        log("  Clicked Create Thread — waiting for live URL ...")

        deadline = time.monotonic() + 45.0
        captcha_notified = False
        while "/thread/new/" in page.url and time.monotonic() < deadline:
            if not captcha_notified:
                try:
                    if page.locator("iframe[src*='recaptcha'], iframe[src*='hcaptcha']").first.is_visible():
                        captcha_notified = True
                        deadline = max(deadline, time.monotonic() + 90.0)
                        play_alert_sound()
                        log("  ⚠️ CAPTCHA visible in Chrome — solve it & click Submit (waiting 90s) ...")
                except Exception:
                    pass
            time.sleep(0.5)

        if "/thread/new/" in page.url:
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
            raise RuntimeError("Stayed on /thread/new/ — check forum validation or cooldown in Chrome")

        return page.url


class GaSoccerForumPlugin(ProBoardsForumPlugin):
    """Posts Google Doc tabs to gasoccerforum.com via Chrome CDP."""

    info = SiteInfo(
        key="gasoccerforum",
        display_name="GA Soccer Forum (ProBoards)",
        login_url="https://gasoccerforum.com/",
        chrome_profile_dir=r"C:\ChromeDebugGaSoccer",
        default_delay=15.0,
        notes="Click Login at top-right on gasoccerforum.com in Chrome before posting.",
    )

    NEW_THREAD_URL = "https://gasoccerforum.com/thread/new/1"

