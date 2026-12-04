"""Scribd PDF Upload plugin (https://www.scribd.com/upload-document)."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Callable

from src.config import PostItem
from src.notifier import play_alert_sound
from src.pdf_generator import create_pdf_from_post
from src.site_plugins import SiteInfo

ROOT = Path(__file__).resolve().parent.parent.parent
PDF_OUTPUT_DIR = ROOT / "generated_pdfs"


def _safe_pdf_slug(title: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-")
    return (cleaned[:45] or "document-guide").lower()


class ScribdPlugin:
    """Generates a PDF from each Google Doc tab and uploads it to Scribd."""

    info = SiteInfo(
        key="scribd",
        display_name="Scribd (PDF Upload)",
        login_url="https://www.scribd.com/upload-document",
        chrome_profile_dir=r"C:\ChromeDebugScribd",
        default_delay=15.0,
        notes="Sign in to scribd.com in Chrome before uploading PDFs.",
    )

    UPLOAD_URL = "https://www.scribd.com/upload-document"

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify Scribd login; wait for user to sign in manually if needed."""
        page.goto(self.UPLOAD_URL, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2.5)

        if "login" not in page.url.lower() and page.locator("input[type='file']").count() > 0:
            log("✓ Logged in to Scribd!")
            return

        play_alert_sound()
        log("⚠️  Please sign in to scribd.com in Chrome (waiting up to 60s) ...")
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            time.sleep(2)
            try:
                if "login" not in page.url.lower() and page.locator("input[type='file']").count() > 0:
                    break
            except Exception:
                pass

        if "login" in page.url.lower() or page.locator("input[type='file']").count() == 0:
            raise RuntimeError("Not logged in to Scribd — please sign in inside Chrome first")

        log("✓ Logged in to Scribd!")

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        PDF_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        slug = _safe_pdf_slug(item.title)
        pdf_path = create_pdf_from_post(
            title=item.title,
            body=item.description,
            output_dir=PDF_OUTPUT_DIR,
            prefix=slug,
        )
        log(f"  📄 Generated PDF: {pdf_path.name} ({pdf_path.stat().st_size // 1024} KB)")

        page.goto(self.UPLOAD_URL, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

        if "login" in page.url.lower() or page.locator("input[type='file']").count() == 0:
            self.ensure_logged_in(page, log)
            page.goto(self.UPLOAD_URL, wait_until="domcontentloaded", timeout=30000)
            time.sleep(2)

        file_input = page.locator("input[type='file']").first
        file_input.set_input_files(str(pdf_path))
        log("  ⬆ Uploaded PDF file — waiting for metadata form ...")

        # Wait for Title input to appear after file upload starts
        title_loc = page.locator(
            "input[name*='title' i], input#title, input[placeholder*='Title' i]"
        ).first
        title_loc.wait_for(state="visible", timeout=35000)
        time.sleep(0.5)

        title_text = item.title[:150]
        title_loc.click()
        title_loc.fill(title_text)
        time.sleep(0.3)

        desc_loc = page.locator(
            "textarea[name*='description' i], textarea#description, textarea"
        ).first
        if desc_loc.is_visible():
            desc_loc.click()
            desc_loc.fill(item.description[:1500])
            time.sleep(0.3)

        log(f"  Filled Title ({len(title_text)} chars) + Description")

        if dry_run:
            log(f"  [DRY-RUN] ✓ Scribd upload form ready: {title_text[:55]}")
            return f"DRY_RUN://{self.UPLOAD_URL}"

        # Click the form's Submit/Done/Publish button (avoid header search button[type='submit'])
        submit_btn = None
        for sel in (
            "button:has-text('Submit')",
            "button:has-text('Done')",
            "button:has-text('Publish')",
            "button:has-text('Save & Continue')",
        ):
            try:
                loc = page.locator(sel).first
                if loc.is_visible():
                    submit_btn = loc
                    break
            except Exception:
                continue

        if submit_btn is None:
            raise RuntimeError("Could not find visible Submit/Publish button on Scribd upload form")

        submit_btn.scroll_into_view_if_needed()
        time.sleep(0.3)
        submit_btn.click()
        log("  Clicked Submit — waiting for live Scribd document URL ...")

        deadline = time.monotonic() + 45.0
        while time.monotonic() < deadline:
            if "/document/" in page.url:
                return page.url
            try:
                doc_link = page.locator("a[href*='/document/']").first
                if doc_link.count() > 0:
                    href = doc_link.get_attribute("href") or ""
                    if "/document/" in href:
                        return href if href.startswith("http") else f"https://www.scribd.com{href}"
            except Exception:
                pass
            time.sleep(0.8)

        raise RuntimeError(f"Could not detect live /document/ URL (current: {page.url})")

