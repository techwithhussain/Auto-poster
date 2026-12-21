"""Hello Poetry plugin (https://hellopoetry.com/write/new)."""

from __future__ import annotations

import re
import time
from typing import Callable

from src.config import PostItem
from src.notifier import play_alert_sound
from src.site_plugins import SiteInfo


class HelloPoetryPlugin:
    """Posts Google Doc tabs or Local Folder items to hellopoetry.com/write/new via Chrome CDP."""

    info = SiteInfo(
        key="hellopoetry",
        display_name="Hello Poetry",
        login_url="https://hellopoetry.com/write/new",
        chrome_profile_dir=r"C:\ChromeDebugHelloPoetry",
        default_delay=8.0,
        notes="Log in once to Hello Poetry in Chrome; fills Title + Body & publishes public post.",
    )

    NEW_POST_URL = "https://hellopoetry.com/write/new"

    def _is_logged_in(self, page) -> bool:
        try:
            if page.locator('a[href*="/logout"]').first.is_visible():
                return True
            if page.get_by_role("textbox", name="Untitled").first.is_visible():
                return True
        except Exception:
            pass
        return False

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify Hello Poetry login in Chrome; wait for manual sign-in if needed."""
        page.goto(self.NEW_POST_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(1.5)
        if self._is_logged_in(page):
            log("✓ Logged in to Hello Poetry!")
            return

        play_alert_sound()
        log("🔐 Please log in to Hello Poetry in Chrome (waiting up to 90s) ...")
        deadline = time.monotonic() + 90.0
        while time.monotonic() < deadline:
            time.sleep(1.5)
            try:
                if "hellopoetry.com" in (page.url or "") and self._is_logged_in(page):
                    log("✓ Logged in to Hello Poetry!")
                    return
                if "hellopoetry.com" in (page.url or "") and "/login" not in (page.url or "") and "/write/new" not in (page.url or ""):
                    page.goto(self.NEW_POST_URL, wait_until="domcontentloaded", timeout=20000)
                    time.sleep(1.2)
                    if self._is_logged_in(page):
                        log("✓ Logged in to Hello Poetry!")
                        return
            except Exception:
                pass

        raise RuntimeError("Not logged in to Hello Poetry — please log in inside Chrome first")

    def _clean_poem_url(self, raw_url: str) -> str:
        """Keep full Hello Poetry /poem/<id>/<slug> URL (strip tracking query params)."""
        return (raw_url or "").split("?")[0]

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        page.goto(self.NEW_POST_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(1.2)

        if not self._is_logged_in(page):
            self.ensure_logged_in(page, log)
            page.goto(self.NEW_POST_URL, wait_until="domcontentloaded", timeout=25000)
            time.sleep(1.2)

        # Title ("Untitled")
        title_box = page.get_by_role("textbox", name="Untitled").first
        title_box.wait_for(state="visible", timeout=12000)
        title_box.click()
        title_box.fill(item.title.strip())
        page.keyboard.press("Space")
        page.keyboard.press("Backspace")

        # Body ("Write the first line...")
        body_text = item.description.strip()
        body_box = page.get_by_role("textbox", name="Write the first line...").first
        body_box.wait_for(state="visible", timeout=10000)
        body_box.click()
        body_box.fill(body_text)
        page.keyboard.press("Space")
        page.keyboard.press("Backspace")

        pub_btn = page.get_by_role("button", name="Publish poem").first
        pub_btn.wait_for(state="visible", timeout=10000)

        # If body is very long (e.g. >15k chars) and Publish stays disabled, trim cleanly to 15,000 chars
        time.sleep(0.5)
        if not pub_btn.is_enabled() and len(body_text) > 15000:
            body_text = body_text[:15000].rsplit(" ", 1)[0].strip()
            body_box.click()
            body_box.fill(body_text)
            page.keyboard.press("Space")
            page.keyboard.press("Backspace")
            time.sleep(0.5)

        # Optional TAGS
        if item.tags:
            try:
                tags_box = page.get_by_role("textbox", name="TAGS").first
                if tags_box.is_visible():
                    tags_box.click()
                    tags_box.fill(", ".join(t.lstrip("#").strip() for t in item.tags[:5] if t.strip()))
            except Exception:
                pass

        log(f"  ✍ Filled Title ({len(item.title.strip())} chars) + {len(body_text):,} chars body")

        if dry_run:
            log(f"  [DRY-RUN] ✓ Form filled: {item.title[:50]}")
            return f"DRY_RUN://{self.NEW_POST_URL}"

        deadline_btn = time.monotonic() + 8.0
        while time.monotonic() < deadline_btn:
            try:
                if pub_btn.is_enabled():
                    break
            except Exception:
                pass
            time.sleep(0.2)

        if not pub_btn.is_enabled():
            raise RuntimeError("Hello Poetry 'Publish poem' button stayed disabled — check Title/Body length or login")

        # Capture current top poem ID on /write/new if any, so we wait for a genuinely new one
        pub_btn.click()
        log("  Clicked Publish poem — waiting for live URL ...")

        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            cur = page.url or ""
            if "/write/new" not in cur and "/poem/" in cur:
                return self._clean_poem_url(cur)
            try:
                if not pub_btn.is_enabled() and not title_box.input_value().strip():
                    break
            except Exception:
                pass
            time.sleep(0.4)

        time.sleep(1.0)
        page.goto("https://hellopoetry.com/my/poems", wait_until="domcontentloaded", timeout=20000)
        first_poem = page.locator('main a[href*="/poem/"], a[href*="/poem/"]:not([href*="list.write-published-latest"])').first
        first_poem.wait_for(state="visible", timeout=10000)
        href = (first_poem.get_attribute("href") or "").strip()
        if href:
            full = f"https://hellopoetry.com{href}" if href.startswith("/") else href
            return self._clean_poem_url(full)

        raise RuntimeError("Could not find published poem URL on /my/poems — check Chrome")

