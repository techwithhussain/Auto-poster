"""BritIronRiders Forum (ProBoards) plugin (https://britironriders.proboards.com/thread/new/4)."""

from __future__ import annotations

import time
from typing import Callable

from src.notifier import play_alert_sound
from src.site_plugins import SiteInfo
from src.site_plugins.gasoccerforum import ProBoardsForumPlugin


class BritIronRidersProboardsPlugin(ProBoardsForumPlugin):
    """Posts Google Doc tabs or Local Folder items to britironriders.proboards.com board 4."""

    info = SiteInfo(
        key="britironriders_proboards",
        display_name="BritIronRiders Forum (ProBoards)",
        login_url="https://britironriders.proboards.com/board/4/bike-year",
        chrome_profile_dir=r"C:\ChromeDebugBritIronRiders",
        default_delay=15.0,
        notes="Log in to ProBoards in Chrome (or uses Guest mode if enabled on board 4).",
    )

    NEW_THREAD_URL = "https://britironriders.proboards.com/thread/new/4"
    GUEST_MODE = False

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify ProBoards login or Guest posting availability on board 4."""
        page.goto(self.NEW_THREAD_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)

        try:
            logout_vis = page.locator("a[href*='logout']").first.is_visible()
            subj_vis = page.locator("input[name='subject']").first.is_visible()
            guest_vis = page.locator("input[name='created_by_guest_name']").first.is_visible()
            if logout_vis and subj_vis:
                self.GUEST_MODE = False
                log("✓ Logged in to BritIronRiders Forum (Account)!")
                return
            if guest_vis and subj_vis:
                self.GUEST_MODE = True
                log("✓ BritIronRiders Forum ready (Guest mode)!")
                return
        except Exception:
            pass

        play_alert_sound()
        log("🔐 Please log in to BritIronRiders (ProBoards) in Chrome (waiting up to 60s) ...")
        login_link = page.locator("a[href*='login']").first
        if login_link.is_visible():
            login_link.click()
        else:
            page.goto("https://login.proboards.com/", wait_until="domcontentloaded", timeout=25000)

        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            time.sleep(2)
            try:
                if "britironriders.proboards.com" in page.url and page.locator("a[href*='logout']").first.is_visible():
                    break
            except Exception:
                pass

        page.goto(self.NEW_THREAD_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)
        if page.locator("input[name='subject']").first.is_visible():
            self.GUEST_MODE = page.locator("input[name='created_by_guest_name']").first.is_visible()
            log("✓ Logged in to BritIronRiders Forum!")
            return

        raise RuntimeError("Not logged in to BritIronRiders Forum — complete login in Chrome first")

