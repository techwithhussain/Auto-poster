"""IJSRA Online Manuscript Submission (Drupal Webform) PDF upload plugin."""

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


class IjsraPlugin:
    """Uploads 1 PDF at a time to Author's Declaration form and extracts the live PDF URL."""

    info = SiteInfo(
        key="ijsra",
        display_name="IJSRA (PDF Upload)",
        login_url="https://ijsra.net/form/online-manuscript-submission",
        chrome_profile_dir=r"C:\ChromeDebugIJSRA",
        default_delay=4.0,
        notes="No login needed! Uploads 1 PDF to Author's Declaration form & copies live URL.",
    )

    FORM_URL = "https://ijsra.net/form/online-manuscript-submission"
    FILE_INPUT_SEL = 'input[name="files[authors_declaration_form]"], #edit-authors-declaration-form-upload'
    PDF_LINK_SEL = (
        '.form-item-authors-declaration-form a[href*=".pdf"], '
        '.form-item-authors-declaration-form a[href*="/files/"], '
        '[id^="edit-authors-declaration-form"] .file a[href]'
    )
    REMOVE_BTN_SEL = (
        '.form-item-authors-declaration-form input[type="submit"][value="Remove"], '
        '.form-item-authors-declaration-form button:has-text("Remove"), '
        '[id^="edit-authors-declaration-form"] input[value="Remove"]'
    )
    ERROR_SEL = '.form-item-authors-declaration-form .messages--error, .messages--error'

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
        if "/form/online-manuscript-submission" not in (page.url or ""):
            page.goto(self.FORM_URL, wait_until="domcontentloaded", timeout=25000)
            time.sleep(0.8)

        file_input = page.locator(self.FILE_INPUT_SEL).first
        if file_input.is_visible():
            return

        # Reload the form instead of clicking Remove (clicking Remove deletes the uploaded PDF on Drupal!)
        page.goto(self.FORM_URL, wait_until="domcontentloaded", timeout=25000)
        file_input.wait_for(state="visible", timeout=15000)

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify ijsra.net manuscript submission form is reachable (no login required)."""
        self._ensure_clean_upload_input(page)
        log("✓ IJSRA form ready (no login needed)!")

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
            log(f"  [DRY-RUN] ✓ Would upload {pdf_path.name} to Author's Declaration form")
            return f"DRY_RUN://{self.FORM_URL}"

        self._ensure_clean_upload_input(page)
        file_input = page.locator(self.FILE_INPUT_SEL).first
        file_input.set_input_files(str(pdf_path))
        log("  ⏳ Uploading PDF to Author's Declaration form ...")

        link_loc = page.locator(self.PDF_LINK_SEL).first
        live_url = ""
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            try:
                if link_loc.is_visible():
                    href = (link_loc.get_attribute("href") or "").strip()
                    if href:
                        live_url = urljoin(self.FORM_URL, href)
                        break
            except Exception:
                pass

            try:
                err_loc = page.locator(self.ERROR_SEL).first
                if err_loc.is_visible():
                    err_txt = err_loc.inner_text(timeout=1000).strip()
                    if err_txt:
                        raise RuntimeError(f"Upload error: {err_txt}")
            except RuntimeError:
                raise
            except Exception:
                pass

            time.sleep(0.35)

        if not live_url:
            raise RuntimeError("PDF uploaded but live URL link did not appear within 25s")

        # Do NOT click Remove: Drupal deletes the uploaded file when Remove is clicked.
        # _ensure_clean_upload_input will reload the form before the next PDF.
        return live_url

