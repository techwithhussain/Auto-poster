"""Monovell Forum (ProBoards) plugin (https://monovell.proboards.com/thread/new/87)."""

from __future__ import annotations

import os
import time
from typing import Callable

from src.site_plugins import SiteInfo
from src.site_plugins.gasoccerforum import ProBoardsForumPlugin


class MonovellProboardsPlugin(ProBoardsForumPlugin):
    """Posts Google Doc tabs as a logged-in user to monovell.proboards.com board 87."""

    info = SiteInfo(
        key="monovell_proboards",
        display_name="Monovell Forum (ProBoards)",
        login_url="https://monovell.proboards.com/board/87/2026-2027-driver-standings",
        chrome_profile_dir=r"C:\ChromeDebugMonovell",
        default_delay=15.0,
        notes="Logs in with MONOVELL_EMAIL / MONOVELL_PASSWORD from .env (no guest posting).",
    )

    NEW_THREAD_URL = "https://monovell.proboards.com/thread/new/87"
    GUEST_MODE = False

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify real ProBoards account login (not guest); auto-fill .env credentials if needed."""
        page.goto(self.NEW_THREAD_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)

        is_logged_in = False
        try:
            logout_vis = page.locator("a[href*='logout']").first.is_visible()
            guest_vis = page.locator("input[name='created_by_guest_name']").first.is_visible()
            is_logged_in = logout_vis and not guest_vis
        except Exception:
            pass

        if is_logged_in:
            log("✓ Logged in to Monovell Forum (Real Account)!")
            return

        log("🔐 Not logged in on Monovell Forum — opening ProBoards login ...")
        login_link = page.locator("a[href*='login']").first
        if login_link.is_visible():
            login_link.click()
        else:
            page.goto("https://login.proboards.com/", wait_until="domcontentloaded", timeout=25000)
        time.sleep(2.5)

        email = os.getenv("MONOVELL_EMAIL", "").strip()
        password = os.getenv("MONOVELL_PASSWORD", "").strip()
        if email and password:
            try:
                email_in = page.locator("input[type='email'], input[name='email']").first
                if email_in.is_visible():
                    email_in.fill(email)
                    time.sleep(0.2)
                pwd_in = page.locator("input[type='password'], input[name='password']").first
                if pwd_in.is_visible():
                    pwd_in.fill(password)
                    time.sleep(0.2)
                sub_btn = page.locator("button[type='submit'], input[type='submit']").first
                if sub_btn.is_visible():
                    sub_btn.click()
                    log("  Submitted Monovell email & password — waiting for login ...")
            except Exception as exc:
                log(f"  ⚠️ Auto-fill login skipped ({exc}) — please log in manually in Chrome.")

        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            time.sleep(2)
            try:
                if "monovell.proboards.com" in page.url and page.locator("a[href*='logout']").first.is_visible():
                    break
            except Exception:
                pass

        page.goto(self.NEW_THREAD_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)
        if page.locator("input[name='created_by_guest_name']").first.is_visible():
            raise RuntimeError("Still in Guest mode on Monovell Forum — complete login in Chrome first")

        log("✓ Logged in to Monovell Forum (Real Account)!")
