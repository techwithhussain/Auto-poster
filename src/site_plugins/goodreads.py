"""Goodreads (Listopia) plugin (https://www.goodreads.com/list/new)."""

from __future__ import annotations

import time
from typing import Callable

from src.config import PostItem
from src.site_plugins import SiteInfo


class GoodreadsPlugin:
    """Posts Google Doc tabs as Goodreads Listopia lists via Chrome CDP."""

    info = SiteInfo(
        key="goodreads",
        display_name="Goodreads (Listopia)",
        login_url="https://www.goodreads.com/user/sign_in",
        chrome_profile_dir=r"C:\ChromeDebugGoodreads",
        default_delay=15.0,
        notes="Sign in on goodreads.com in Chrome before posting to /list/new.",
    )

    NEW_LIST_URL = "https://www.goodreads.com/list/new"

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify Goodreads login; wait for user to sign in manually if redirected."""
        page.goto(self.NEW_LIST_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)

        if "/list/new" in page.url and page.locator("input#list_title, input[name='list[title]']").first.is_visible():
            log("✓ Logged in to Goodreads!")
            return

        log("⚠️  Not logged in on goodreads.com. Chrome mein Sign In karo (waiting 60s) ...")
        page.goto(self.info.login_url, wait_until="domcontentloaded", timeout=25000)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            time.sleep(2)
            try:
                if "goodreads.com" in page.url and "/user/sign_in" not in page.url and "/user/new" not in page.url:
                    break
            except Exception:
                pass

        page.goto(self.NEW_LIST_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)
        if "/list/new" not in page.url:
            raise RuntimeError("Not logged in to Goodreads — please sign in inside Chrome first")

        log("✓ Logged in to Goodreads!")

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        page.goto(self.NEW_LIST_URL, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

        title_in = page.locator("input#list_title, input[name='list[title]']").first
        if "/list/new" not in page.url or not title_in.is_visible():
            self.ensure_logged_in(page, log)
            page.goto(self.NEW_LIST_URL, wait_until="domcontentloaded", timeout=30000)
            time.sleep(2)

        title_text = item.title[:200]
        title_in = page.locator("input#list_title, input[name='list[title]']").first
        title_in.wait_for(state="visible", timeout=15000)
        title_in.click()
        title_in.fill(title_text)
        time.sleep(0.3)

        desc_in = page.locator("textarea#list_description, textarea[name='list[description]']").first
        desc_in.wait_for(state="visible", timeout=10000)
        desc_in.click()
        desc_in.fill(item.description)
        time.sleep(0.3)

        tags_in = page.locator("input#list_tags, input[name='list[tags]']").first
        if tags_in.is_visible():
            tags_in.fill((item.tags or "travel, guide")[:100])
            time.sleep(0.2)

        log(f"  Filled List Title ({len(title_text)} chars) + {len(item.description):,} chars description")

        if dry_run:
            log(f"  [DRY-RUN] ✓ Goodreads form filled: {title_text[:55]}")
            return f"DRY_RUN://{self.NEW_LIST_URL}"

        submit_btn = page.locator("input[type='submit'][name='commit'], button[type='submit']").first
        submit_btn.wait_for(state="visible", timeout=10000)
        submit_btn.click()
        log("  Clicked Create List — waiting for live URL ...")

        deadline = time.monotonic() + 25.0
        while "/list/show/" not in page.url and time.monotonic() < deadline:
            time.sleep(0.5)

        if "/list/show/" not in page.url:
            raise RuntimeError(f"Did not redirect to /list/show/ (current URL: {page.url})")

        return page.url

