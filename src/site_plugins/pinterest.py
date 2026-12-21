"""Pinterest Pin creation plugin (https://in.pinterest.com/pin-creation-tool/)."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin

from src.config import PostItem
from src.notifier import play_alert_sound
from src.site_plugins import SiteInfo
from src.site_plugins.instagram import resolve_instagram_images

MAX_TITLE_LENGTH = 100
MAX_DESC_LENGTH = 500


def build_pinterest_title(title: str, max_len: int = MAX_TITLE_LENGTH) -> str:
    """Return a clean Pin title within Pinterest's 100-char limit."""
    clean = re.sub(r"\s+", " ", (title or "")).strip()
    if len(clean) <= max_len:
        return clean
    cut = clean[:max_len]
    sp = cut.rfind(" ")
    return (cut[:sp] if sp > int(max_len * 0.6) else cut).rstrip()


def build_pinterest_description(title: str, description: str, max_len: int = MAX_DESC_LENGTH) -> str:
    """Return a clean Pin description within Pinterest's 500-char limit."""
    clean_desc = (description or title or "").strip()
    if len(clean_desc) <= max_len:
        return clean_desc
    cut = clean_desc[:max_len]
    nl = cut.rfind("\n")
    if nl > int(max_len * 0.6):
        return cut[:nl].rstrip()
    sp = cut.rfind(" ")
    if sp > int(max_len * 0.6):
        return cut[:sp].rstrip()
    return cut.rstrip()


class PinterestPlugin:
    """Creates image Pins on Pinterest (Title + Description + Publish) via Chrome CDP."""

    info = SiteInfo(
        key="pinterest",
        display_name="Pinterest (Create Pin)",
        login_url="https://in.pinterest.com/pin-creation-tool/",
        chrome_profile_dir=r"C:\ChromeDebugPinterest",
        default_delay=5.0,
        notes="Log in to Pinterest in Chrome; select 1 image or folder, fills Title + Description & publishes.",
    )

    CREATE_PIN_URL = "https://in.pinterest.com/pin-creation-tool/"

    def __init__(self) -> None:
        self._post_index = 0
        self._profile_url: str | None = None

    def _is_logged_in(self, page) -> bool:
        try:
            if page.get_by_role("heading", name="Create Pin").first.is_visible():
                return True
            if page.locator('a[aria-label="Your profile"], input[type="file"]').first.is_visible():
                return True
        except Exception:
            pass
        return False

    def _capture_profile_url(self, page) -> str | None:
        if self._profile_url:
            return self._profile_url
        try:
            loc = page.get_by_role("link", name="Your profile").first
            if loc.is_visible():
                href = (loc.get_attribute("href") or "").strip()
                if href:
                    self._profile_url = urljoin("https://in.pinterest.com", href)
                    return self._profile_url
        except Exception:
            pass
        return None

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify Pinterest login in Chrome; wait for manual login if needed."""
        page.goto(self.CREATE_PIN_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(1.5)
        if self._is_logged_in(page):
            self._capture_profile_url(page)
            log("✓ Logged in to Pinterest!")
            return

        play_alert_sound()
        log("🔐 Please log in to Pinterest in Chrome (waiting up to 90s) ...")
        deadline = time.monotonic() + 90.0
        while time.monotonic() < deadline:
            time.sleep(1.5)
            try:
                if "pinterest." in (page.url or "") and "/login" not in (page.url or ""):
                    if self._is_logged_in(page):
                        self._capture_profile_url(page)
                        log("✓ Logged in to Pinterest!")
                        return
                    page.goto(self.CREATE_PIN_URL, wait_until="domcontentloaded", timeout=20000)
                    time.sleep(1.2)
                    if self._is_logged_in(page):
                        self._capture_profile_url(page)
                        log("✓ Logged in to Pinterest!")
                        return
            except Exception:
                pass

        raise RuntimeError("Not logged in to Pinterest — please log in inside Chrome first")

    def _prepare_clean_pin_editor(self, page) -> None:
        if "pin-creation-tool" not in (page.url or ""):
            page.goto(self.CREATE_PIN_URL, wait_until="domcontentloaded", timeout=25000)
            time.sleep(1.0)

        file_input = page.locator('input[type="file"]').first
        if file_input.count() > 0:
            return

        # If a draft is open, clicking enabled "Create new" opens a clean editor immediately
        try:
            create_new = page.get_by_role("button", name="Create new").first
            if create_new.is_visible() and create_new.is_enabled():
                create_new.click()
                time.sleep(0.5)
                if page.locator('input[type="file"]').count() > 0:
                    return
        except Exception:
            pass

        page.goto(self.CREATE_PIN_URL, wait_until="domcontentloaded", timeout=25000)
        page.locator('input[type="file"]').first.wait_for(state="attached", timeout=12000)

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        media_path = os.getenv("PINTEREST_MEDIA_PATH", "").strip()
        images = resolve_instagram_images(media_path)
        image_file = images[self._post_index % len(images)]

        pin_title = build_pinterest_title(item.title)
        pin_desc = build_pinterest_description(item.title, item.description)

        self._prepare_clean_pin_editor(page)
        if not self._is_logged_in(page):
            self.ensure_logged_in(page, log)
            self._prepare_clean_pin_editor(page)
        self._capture_profile_url(page)

        file_input = page.locator('input[type="file"]').first
        file_input.set_input_files(str(image_file))
        log(f"  🖼 Uploaded image: {image_file.name}")

        publish_btn = page.get_by_role("button", name="Publish").first
        publish_btn.wait_for(state="visible", timeout=15000)

        # Fill Title
        title_box = page.get_by_role("textbox", name="Title").first
        title_box.wait_for(state="visible", timeout=10000)
        title_box.click()
        title_box.fill(pin_title)

        # Fill Description (rich-text combobox "Describe your Pin")
        desc_box = page.locator(
            '[role="combobox"][aria-label*="Describe your Pin" i], '
            '[aria-label="Describe your Pin"], '
            'div[contenteditable="true"][aria-label*="Describe" i]'
        ).first
        if not desc_box.is_visible():
            desc_box = page.get_by_role("combobox", name=re.compile("Describe your Pin", re.I)).first
        desc_box.wait_for(state="visible", timeout=10000)
        desc_box.click()
        time.sleep(0.2)
        try:
            desc_box.fill(pin_desc)
        except Exception:
            page.keyboard.insert_text(pin_desc)

        log(f"  ✍ Filled Title ({len(pin_title)} chars) + Description ({len(pin_desc)} chars)")

        if dry_run:
            log(f"  [DRY-RUN] ✓ Pin ready: {pin_title[:50]}")
            self._post_index += 1
            return f"DRY_RUN://{self.CREATE_PIN_URL}"

        # Wait briefly for Publish to be enabled
        deadline_btn = time.monotonic() + 8.0
        while time.monotonic() < deadline_btn:
            try:
                if publish_btn.is_enabled():
                    break
            except Exception:
                pass
            time.sleep(0.2)

        publish_btn.click()
        log("  Clicked Publish — waiting for live Pin URL ...")

        live_url = ""
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            cur = page.url or ""
            if "/pin/" in cur:
                live_url = cur
                break
            try:
                pin_link = page.locator('a[href*="/pin/"]').first
                if pin_link.is_visible():
                    href = (pin_link.get_attribute("href") or "").strip()
                    if "/pin/" in href:
                        live_url = urljoin("https://in.pinterest.com", href)
                        break
            except Exception:
                pass
            try:
                if page.locator('text=/Your Pin has been published|Pin published/i').first.is_visible():
                    break
            except Exception:
                pass
            time.sleep(0.4)

        self._post_index += 1

        if live_url:
            return live_url

        # Fallback: check user's profile Created/Saved pins for the newest /pin/ link
        profile_url = self._capture_profile_url(page)
        if profile_url:
            try:
                created_url = profile_url.rstrip("/") + "/_created/"
                page.goto(created_url, wait_until="domcontentloaded", timeout=20000)
                first_pin = page.locator('a[href*="/pin/"]').first
                first_pin.wait_for(state="visible", timeout=8000)
                href = (first_pin.get_attribute("href") or "").strip()
                if href:
                    return urljoin("https://in.pinterest.com", href)
            except Exception:
                pass

        return profile_url or self.CREATE_PIN_URL

