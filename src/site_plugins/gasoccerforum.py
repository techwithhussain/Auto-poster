"""GA Soccer Forum (ProBoards) plugin (https://gasoccerforum.com/thread/new/1)."""

from __future__ import annotations

import os
import time
from typing import Callable

from src.config import PostItem
from src.site_plugins import SiteInfo


class GaSoccerForumPlugin:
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

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify ProBoards login; wait for user to log in manually if needed."""
        page.goto(self.NEW_THREAD_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)

        if page.locator("input[name='subject']").first.is_visible():
            log("✓ Logged in to GA Soccer Forum!")
            return

        log("⚠️  Not logged in on gasoccerforum.com. Chrome mein top-right 'Login' se sign in karo (waiting 45s) ...")
        page.goto("https://gasoccerforum.com/", wait_until="domcontentloaded", timeout=25000)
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
            raise RuntimeError("Not logged in to GA Soccer Forum — please log in inside Chrome first")

        log("✓ Logged in to GA Soccer Forum!")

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
        if not subject_input.is_visible():
            self.ensure_logged_in(page, log)
            page.goto(self.NEW_THREAD_URL, wait_until="domcontentloaded", timeout=30000)
            time.sleep(2)

        # Fill Subject (ProBoards subject max length is 100 chars)
        subject_text = item.title[:100]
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
            iframe_loc = page.frame_locator("iframe.ui-wysiwyg-iframe").locator("body")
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

        deadline = time.monotonic() + 25.0
        while "/thread/new/" in page.url and time.monotonic() < deadline:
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
            raise RuntimeError("Stayed on /thread/new/1 — check forum validation or cooldown in Chrome")

        return page.url

