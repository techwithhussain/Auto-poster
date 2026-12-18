"""Shears Foundation Contact Webform (Drupal) PDF upload plugin (https://shearsfoundation.org/contact)."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin

from src.config import PostItem
from src.pdf_generator import create_pdf_from_post
from src.site_plugins import SiteInfo

ROOT = Path(__file__).resolve().parent.parent.parent
PDF_OUTPUT_DIR = ROOT / "generated_pdfs"


class ShearsFoundationPlugin:
    """Uploads PDFs via Drupal Webform AJAX file input and extracts the live PDF URL."""

    info = SiteInfo(
        key="shears_foundation",
        display_name="Shears Foundation (PDF Upload)",
        login_url="https://shearsfoundation.org/contact",
        chrome_profile_dir=r"C:\ChromeDebugShears",
        default_delay=5.0,
        notes="No login needed! Chooses PDF on Contact form & extracts live PDF URL.",
    )

    CONTACT_URL = "https://shearsfoundation.org/contact"

    def _short_pdf_stem(self, tab_name: str, title: str) -> str:
        """Build a short, clean filename (e.g. 001_Emirates_Schedule_Change) without cutting words."""
        clean_title = re.sub(r"^\s*(?:\{\{.*?\}\}|\[.*?\]|【.*?】|\(.*?\))\s*", "", title or "")
        words = re.findall(r"[A-Za-z0-9]+", clean_title)
        chosen: list[str] = []
        for w in words[:4]:
            candidate = "_".join([*chosen, w])
            if chosen and len(candidate) > 26:
                break
            chosen.append(w)
        slug = "_".join(chosen)[:26].strip("_") or "document"
        tab_digits = re.findall(r"\d+", tab_name or "")
        prefix = f"{int(tab_digits[0]):03d}" if tab_digits else re.sub(r"[^A-Za-z0-9]+", "", tab_name or "")[:6]
        return f"{prefix}_{slug}" if prefix else slug

    def _resolve_pdf_for_item(self, item: PostItem) -> Path:
        if item.tab_id.startswith("local:"):
            local_folder = os.getenv("LOCAL_FOLDER_PATH", "").strip()
            if local_folder:
                candidate = Path(local_folder) / item.tab_name
                if candidate.is_file() and candidate.suffix.lower() == ".pdf":
                    return candidate
        return create_pdf_from_post(
            item.title,
            item.description,
            PDF_OUTPUT_DIR,
            filename_override=self._short_pdf_stem(item.tab_name, item.title),
        )

    def _ensure_clean_upload_input(self, page) -> None:
        if "/contact" not in (page.url or ""):
            page.goto(self.CONTACT_URL, wait_until="domcontentloaded", timeout=25000)
            time.sleep(1.0)

        file_input = page.locator('input[type="file"][id*="edit-document-upload"]').first
        if file_input.is_visible():
            return

        # If a previous file is still attached, click Remove so the upload input reappears
        remove_btn = page.locator(
            '#ajax-wrapper input[type="submit"][value="Remove"], '
            '#ajax-wrapper button:has-text("Remove")'
        ).first
        if remove_btn.is_visible():
            remove_btn.click()
            try:
                file_input.wait_for(state="visible", timeout=8000)
                return
            except Exception:
                pass

        page.goto(self.CONTACT_URL, wait_until="domcontentloaded", timeout=25000)
        file_input.wait_for(state="visible", timeout=15000)

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify shearsfoundation.org/contact form is reachable (no login required)."""
        self._ensure_clean_upload_input(page)
        log("✓ Shears Foundation form ready (no login needed)!")

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        pdf_path = self._resolve_pdf_for_item(item)
        log(f"  📄 PDF ready: {pdf_path.name}")

        if dry_run:
            log(f"  [DRY-RUN] ✓ Would upload {pdf_path.name}")
            return f"DRY_RUN://{self.CONTACT_URL}"

        self._ensure_clean_upload_input(page)
        file_input = page.locator('input[type="file"][id*="edit-document-upload"]').first
        file_input.set_input_files(str(pdf_path))
        log("  ⏳ Uploading PDF via Drupal AJAX ...")

        link_loc = page.locator(
            '#ajax-wrapper a[href*=".pdf"], '
            '.js-webform-type-webform-document-file a[href*="/files/"], '
            '#ajax-wrapper .file a[href]'
        ).first

        live_url = ""
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            try:
                if link_loc.is_visible():
                    href = (link_loc.get_attribute("href") or "").strip()
                    if href:
                        live_url = urljoin(self.CONTACT_URL, href)
                        break
            except Exception:
                pass

            try:
                err_loc = page.locator("#ajax-wrapper .messages--error, .messages--error").first
                if err_loc.is_visible():
                    err_txt = err_loc.inner_text(timeout=1000).strip()
                    if err_txt:
                        raise RuntimeError(f"Upload error: {err_txt}")
            except RuntimeError:
                raise
            except Exception:
                pass

            time.sleep(0.4)

        if not live_url:
            raise RuntimeError("PDF uploaded but live URL link did not appear within 25s")

        # Reset the AJAX widget for the next PDF
        try:
            remove_btn = page.locator(
                '#ajax-wrapper input[type="submit"][value="Remove"], '
                '#ajax-wrapper button:has-text("Remove")'
            ).first
            if remove_btn.is_visible():
                remove_btn.click()
                page.locator('input[type="file"][id*="edit-document-upload"]').first.wait_for(
                    state="visible", timeout=6000
                )
        except Exception:
            pass

        return live_url

