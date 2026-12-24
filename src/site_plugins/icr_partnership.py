"""ICR Partnership (Drupal Webform) PDF upload plugin (statement_of_willingness)."""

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


class IcrPartnershipPlugin:
    """Uploads 1 PDF at a time to statement_of_willingness and extracts the live PDF URL."""

    info = SiteInfo(
        key="icr_partnership",
        display_name="ICR Partnership (PDF Upload)",
        login_url="https://www.icrpartnership.org/partner-application",
        chrome_profile_dir=r"C:\ChromeDebugICRP",
        default_delay=2.0,
        notes="No login needed! Uploads 1 PDF to statement_of_willingness & copies live URL.",
    )

    FORM_URL = "https://www.icrpartnership.org/partner-application"
    DETAILS_SUMMARY_SEL = '#edit-supplementary-information > summary[aria-expanded="false"]'
    FILE_INPUT_SEL = 'input[name="files[statement_of_willingness]"], #edit-statement-of-willingness-upload'
    PDF_LINK_SEL = (
        '.form-item-statement-of-willingness a[href*=".pdf"], '
        '.form-item-statement-of-willingness a[href*="/files/"], '
        '[id^="edit-statement-of-willingness"] .file a[href]'
    )
    ERROR_SEL = '.form-item-statement-of-willingness .messages--error, .messages--error'

    def _short_pdf_stem(self, tab_name: str, title: str) -> str:
        """Build a short, clean filename without cutting words."""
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

    def _expand_supplementary_if_needed(self, page) -> None:
        try:
            page.evaluate(
                "const d = document.querySelector('#edit-supplementary-information'); "
                "if (d && !d.open) { d.open = true; }"
            )
        except Exception:
            pass

    def _ensure_clean_upload_input(self, page) -> None:
        if "/partner-application" not in (page.url or ""):
            page.goto(self.FORM_URL, wait_until="domcontentloaded", timeout=25000)
            time.sleep(0.5)

        self._expand_supplementary_if_needed(page)
        file_input = page.locator(self.FILE_INPUT_SEL).first
        if file_input.is_visible():
            return

        # Reload form instead of clicking Remove (clicking Remove deletes the uploaded PDF on Drupal)
        page.goto(self.FORM_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(0.4)
        self._expand_supplementary_if_needed(page)
        file_input.wait_for(state="visible", timeout=15000)

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify icrpartnership.org partner-application form is reachable (no login required)."""
        self._ensure_clean_upload_input(page)
        log("✓ ICR Partnership form ready (no login needed)!")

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
            log(f"  [DRY-RUN] ✓ Would upload {pdf_path.name} to statement_of_willingness")
            return f"DRY_RUN://{self.FORM_URL}"

        self._ensure_clean_upload_input(page)
        file_input = page.locator(self.FILE_INPUT_SEL).first
        file_input.set_input_files(str(pdf_path))
        log("  ⏳ Uploading PDF to statement_of_willingness ...")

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

            time.sleep(0.3)

        if not live_url:
            raise RuntimeError("PDF uploaded but live URL link did not appear within 25s")

        # Do NOT click Remove: Drupal deletes the uploaded file when Remove is clicked.
        return live_url

