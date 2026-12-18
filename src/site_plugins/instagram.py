"""Instagram plugin (https://www.instagram.com/) via Chrome CDP."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Callable

from src.config import PostItem
from src.notifier import play_alert_sound
from src.site_plugins import SiteInfo

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_CAPTION_LENGTH = 2200


def _natural_sort_key(path: Path) -> list[int | str]:
    """Sort filenames naturally so 2.png comes before 10.png."""
    parts = re.split(r"(\d+)", path.name.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def resolve_instagram_images(media_path: str) -> list[Path]:
    """Return ordered list of image files from a single image path or a directory."""
    raw = (media_path or "").strip().strip('"')
    if not raw:
        raise ValueError("Instagram Image / Folder select karein pehle.")
    p = Path(raw)
    if not p.exists():
        raise FileNotFoundError(f"Instagram media path not found: {p}")
    if p.is_file():
        if p.suffix.lower() not in IMAGE_EXTENSIONS:
            raise ValueError(f"Unsupported image format: {p.suffix} (use .jpg, .jpeg, .png, .webp)")
        return [p]
    if p.is_dir():
        images = sorted(
            [f for f in p.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS],
            key=_natural_sort_key,
        )
        if not images:
            raise ValueError(f"No .jpg/.png/.webp images found in folder: {p}")
        return images
    raise ValueError(f"Invalid Instagram media path: {p}")


def _trim_at_boundary(text: str, limit: int) -> str:
    """Trim text cleanly at a newline or space boundary within `limit` characters."""
    if len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    cut = text[:limit]
    nl = cut.rfind("\n")
    if nl > int(limit * 0.6):
        return cut[:nl].rstrip()
    sp = cut.rfind(" ")
    if sp > int(limit * 0.6):
        return cut[:sp].rstrip()
    return cut.rstrip()


def build_instagram_caption(
    title: str,
    description: str,
    tags: list[str] | None = None,
    max_len: int = MAX_CAPTION_LENGTH,
) -> str:
    """Build an Instagram caption (<= 2200 chars), preserving trailing #hashtags if trimmed."""
    clean_title = (title or "").strip()
    clean_desc = (description or "").strip()

    if clean_title and clean_desc:
        if clean_desc.lower().startswith(clean_title.lower()):
            full_text = clean_desc
        else:
            full_text = f"{clean_title}\n\n{clean_desc}"
    else:
        full_text = clean_title or clean_desc

    extra_tags = [
        t if t.startswith("#") else f"#{re.sub(r'[^A-Za-z0-9_]+', '', t)}"
        for t in (tags or [])
        if t and re.sub(r"[^A-Za-z0-9_#]+", "", t)
    ]
    if extra_tags:
        missing = [t for t in extra_tags if t.lower() not in full_text.lower()]
        if missing:
            full_text = f"{full_text}\n\n{' '.join(missing)}".strip()

    if len(full_text) <= max_len:
        return full_text

    # Preserve a trailing hashtags block if present
    hashtag_match = re.search(r"(\n\s*(?:🏷️[^\n]*\n+)?(?:#[A-Za-z0-9_]+(?:\s+#[A-Za-z0-9_]+)*\s*)+)$", full_text)
    if hashtag_match:
        tail = hashtag_match.group(1).strip()
        if len(tail) + 10 < max_len:
            body_limit = max_len - len(tail) - 2
            body = _trim_at_boundary(full_text[: hashtag_match.start()].rstrip(), body_limit)
            return f"{body}\n\n{tail}".strip()

    return _trim_at_boundary(full_text, max_len)


class InstagramPlugin:
    """Posts single-image + caption posts to Instagram Web via Chrome CDP."""

    info = SiteInfo(
        key="instagram",
        display_name="Instagram (Photo + Caption)",
        login_url="https://www.instagram.com/",
        chrome_profile_dir=r"C:\ChromeDebugInstagram",
        default_delay=7.0,
        notes="Log in to Instagram in Chrome; select 1 flyer image or an image folder.",
    )

    def __init__(self) -> None:
        self._post_index = 0
        self._profile_url: str | None = None

    def _is_logged_in(self, page) -> bool:
        for sel in (
            'a:has(svg[aria-label="Post"])',
            'a:has(svg[aria-label="New post"])',
            'a[href="/"]:has(svg[aria-label="Home"])',
        ):
            try:
                if page.locator(sel).first.is_visible():
                    return True
            except Exception:
                pass
        return False

    def _capture_profile_url(self, page) -> str | None:
        if self._profile_url:
            return self._profile_url
        for sel in (
            'a[href^="/"]:has(img[alt*="profile picture" i])',
            'a[aria-label*="profile picture" i]',
        ):
            try:
                loc = page.locator(sel).first
                if loc.is_visible():
                    href = (loc.get_attribute("href") or "").strip()
                    if href.startswith("/") and len(href) > 2:
                        self._profile_url = f"https://www.instagram.com{href}"
                        return self._profile_url
            except Exception:
                pass
        return None

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify Instagram login in Chrome; wait for manual login if needed."""
        page.goto("https://www.instagram.com/", wait_until="domcontentloaded", timeout=25000)
        deadline_init = time.monotonic() + 5.0
        while time.monotonic() < deadline_init:
            if self._is_logged_in(page):
                self._capture_profile_url(page)
                log("✓ Logged in to Instagram!")
                return
            try:
                if page.locator('input[name="username"]').first.is_visible():
                    break
            except Exception:
                pass
            time.sleep(0.4)

        play_alert_sound()
        log("🔐 Please log in to Instagram in Chrome (waiting up to 90s) ...")
        deadline = time.monotonic() + 90.0
        while time.monotonic() < deadline:
            if self._is_logged_in(page):
                self._capture_profile_url(page)
                log("✓ Logged in to Instagram!")
                return
            time.sleep(1.0)

        raise RuntimeError("Not logged in to Instagram — please log in inside Chrome first")

    def _open_create_modal(self, page) -> None:
        dialog = page.locator('div[role="dialog"]').first
        for attempt in range(3):
            if dialog.is_visible():
                return
            if attempt > 0:
                try:
                    page.keyboard.press("Escape")
                except Exception:
                    pass
                page.goto("https://www.instagram.com/", wait_until="domcontentloaded", timeout=25000)
                time.sleep(1.2)

            # Direct "Post" sidebar link or "Create" -> "Post"
            direct_post = page.locator('a:has(svg[aria-label="Post"])').first
            if direct_post.is_visible():
                direct_post.click()
            else:
                create_btn = page.locator('a:has(svg[aria-label="New post"]), a:has-text("Create")').first
                create_btn.wait_for(state="visible", timeout=10000)
                create_btn.click()
                time.sleep(0.5)
                sub_post = page.locator('div[role="menu"] >> text=Post, a:has-text("Post")').first
                if sub_post.is_visible():
                    sub_post.click()

            try:
                dialog.wait_for(state="visible", timeout=4500)
                return
            except Exception:
                # Sometimes clicking "Create"/"Post" opens a submenu on first click
                try:
                    sub_post = page.locator('div[role="menu"] >> text=Post, span:text-is("Post")').first
                    if sub_post.is_visible():
                        sub_post.click()
                        dialog.wait_for(state="visible", timeout=4500)
                        return
                except Exception:
                    pass

        dialog.wait_for(state="visible", timeout=5000)

    def _click_dialog_button(self, page, label: str, timeout: int = 12000) -> None:
        btn = page.locator(
            f'div[role="dialog"] button:has-text("{label}"), '
            f'div[role="dialog"] div[role="button"]:has-text("{label}")'
        ).first
        btn.wait_for(state="visible", timeout=timeout)
        btn.click()

    def _close_modal_if_open(self, page) -> None:
        try:
            close_btn = page.locator('button[aria-label="Close"], [role="button"]:has(svg[aria-label="Close"])').first
            if close_btn.is_visible():
                close_btn.click()
                time.sleep(0.3)
            discard = page.locator('button:has-text("Discard")').first
            if discard.is_visible():
                discard.click()
                time.sleep(0.3)
        except Exception:
            pass

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        media_path = os.getenv("INSTAGRAM_MEDIA_PATH", "").strip()
        images = resolve_instagram_images(media_path)
        image_file = images[self._post_index % len(images)]
        caption = build_instagram_caption(item.title, item.description, item.tags)

        if (page.url or "").rstrip("/") != "https://www.instagram.com":
            page.goto("https://www.instagram.com/", wait_until="domcontentloaded", timeout=25000)
            time.sleep(1.0)

        if not self._is_logged_in(page):
            self.ensure_logged_in(page, log)
        self._capture_profile_url(page)

        self._open_create_modal(page)

        file_input = page.locator('div[role="dialog"] input[type="file"]').first
        file_input.set_input_files(str(image_file))
        log(f"  🖼 Uploaded image: {image_file.name}")

        # Step 1: Crop -> Next
        self._click_dialog_button(page, "Next", timeout=15000)
        time.sleep(0.5)

        # Step 2: Filter -> Next
        self._click_dialog_button(page, "Next", timeout=10000)
        time.sleep(0.5)

        # Step 3: Caption
        caption_box = page.locator(
            'div[role="dialog"] div[role="textbox"], '
            'div[role="dialog"] div[aria-label*="caption" i], '
            'div[role="dialog"] textarea[aria-label*="caption" i]'
        ).first
        caption_box.wait_for(state="visible", timeout=10000)
        caption_box.click()
        try:
            caption_box.fill(caption)
        except Exception:
            page.keyboard.insert_text(caption)
        time.sleep(0.3)
        log(f"  ✍ Filled caption ({len(caption)} chars)")

        if dry_run:
            log(f"  [DRY-RUN] ✓ Image + caption ready: {image_file.name}")
            self._close_modal_if_open(page)
            self._post_index += 1
            return "DRY_RUN://https://www.instagram.com/"

        # Step 4: Share
        self._click_dialog_button(page, "Share", timeout=10000)
        log("  Clicked Share — waiting for Instagram confirmation ...")

        shared = False
        deadline = time.monotonic() + 35.0
        while time.monotonic() < deadline:
            try:
                if page.locator('text=/Your post has been shared|Post shared/i').first.is_visible():
                    shared = True
                    break
                if not page.locator('div[role="dialog"]').first.is_visible():
                    shared = True
                    break
            except Exception:
                pass
            time.sleep(0.5)

        if not shared:
            raise RuntimeError("Instagram Share confirmation timed out — check Chrome for errors or checkpoint")

        self._close_modal_if_open(page)
        self._post_index += 1

        # Fetch the newly created post URL from the user's profile grid
        profile_url = self._capture_profile_url(page)
        if profile_url:
            try:
                page.goto(profile_url, wait_until="domcontentloaded", timeout=20000)
                first_post = page.locator('main a[href*="/p/"]').first
                first_post.wait_for(state="visible", timeout=10000)
                href = (first_post.get_attribute("href") or "").strip()
                if href:
                    return f"https://www.instagram.com{href}" if href.startswith("/") else href
            except Exception:
                pass

        return profile_url or "https://www.instagram.com/"

