"""Ultimate Guitar Forum plugin (https://www.ultimate-guitar.com/forum/thread/create?forum_id=35)."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Callable

from src.config import PostItem
from src.pdf_generator import create_pdf_from_post
from src.site_plugins import SiteInfo

ROOT = Path(__file__).resolve().parent.parent.parent
PDF_OUTPUT_DIR = ROOT / "generated_pdfs"


def _short_two_words(title: str) -> str:
    """Extract 2 clean words without spaces for short titles & short PDF URLs."""
    cleaned = re.sub(r"\{\{.*?\}\}|\[.*?\]|\(.*?\)", " ", title)
    words = [w for w in re.findall(r"[A-Za-z]+", cleaned) if len(w) >= 2]
    if len(words) >= 2:
        return f"{words[0]}{words[1]}"
    if len(words) == 1:
        return f"{words[0]}Guide"
    return "TravelGuide"


class UltimateGuitarPlugin:
    """Posts Google Doc tabs as Title + PDF attachment to Ultimate Guitar Forum."""

    info = SiteInfo(
        key="ultimate_guitar",
        display_name="Ultimate Guitar Forum (PDF Upload)",
        login_url="https://www.ultimate-guitar.com/forum/thread/create?forum_id=35",
        chrome_profile_dir=r"C:\ChromeDebugUG",
        default_delay=15.0,
        notes="Log in to ultimate-guitar.com in Chrome (antigravity1112222@gmail.com) before posting.",
    )

    CREATE_URL = "https://www.ultimate-guitar.com/forum/thread/create?forum_id=35"

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        page.goto(self.CREATE_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)

        title_loc = page.locator("input[placeholder*='Enter title' i], input[name*='title' i], input[name='subject']").first
        if title_loc.is_visible():
            log("✓ Logged in to Ultimate Guitar Forum!")
            return

        log("⚠️  Please log in to Ultimate Guitar in Chrome (waiting up to 45s) ...")
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            time.sleep(2)
            try:
                if title_loc.is_visible():
                    break
            except Exception:
                pass

        if not title_loc.is_visible():
            raise RuntimeError("Not logged in to Ultimate Guitar — please log in inside Chrome first")

        log("✓ Logged in to Ultimate Guitar Forum!")

    @staticmethod
    def _fill_body(page, text: str) -> None:
        """Fill the Draft.js / contenteditable / textarea editor natively."""
        draft = page.locator("div.public-DraftEditor-content[contenteditable='true'], div[contenteditable='true']").first
        if draft.is_visible():
            draft.click()
            time.sleep(0.2)
            page.keyboard.press("Control+a")
            page.keyboard.press("Backspace")
            time.sleep(0.2)
            page.keyboard.insert_text(text)
            return

        for sel in ("textarea[name='message']", "textarea[name='body']", "textarea"):
            try:
                loc = page.locator(sel).first
                if loc.is_visible():
                    loc.click()
                    loc.fill(text)
                    return
            except Exception:
                continue

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        short_tag = _short_two_words(item.title)

        # 1. Generate PDF with short 2-word filename (no spaces) for short live URL
        pdf_path = create_pdf_from_post(
            title=item.title,
            body=item.description,
            output_dir=PDF_OUTPUT_DIR,
            prefix="",
        )
        short_pdf_path = pdf_path.with_name(f"{short_tag}.pdf")
        if short_pdf_path.exists():
            short_pdf_path.unlink()
        pdf_path.rename(short_pdf_path)
        pdf_path = short_pdf_path
        log(f"  📄 PDF ready: {pdf_path.name}")

        page.goto(self.CREATE_URL, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

        title_loc = page.locator("input[placeholder*='Enter title' i], input[name*='title' i], input[name='subject']").first
        if not title_loc.is_visible():
            self.ensure_logged_in(page, log)
            page.goto(self.CREATE_URL, wait_until="domcontentloaded", timeout=30000)
            time.sleep(2)
            title_loc = page.locator("input[placeholder*='Enter title' i], input[name*='title' i], input[name='subject']").first

        # 2. Fill short 2-word title (no spaces) in Title + Body box
        title_loc.wait_for(state="visible", timeout=15000)
        title_loc.click()
        title_loc.fill(short_tag)
        time.sleep(0.3)

        self._fill_body(page, short_tag)
        time.sleep(0.3)
        log(f"  ✓ Filled Title + Body: {short_tag}")

        # 3. Upload PDF attachment
        file_input = page.locator("input[type='file']").first
        file_input.set_input_files(str(pdf_path))
        time.sleep(3)
        log(f"  ✓ PDF attached: {pdf_path.name}")

        if dry_run:
            log(f"  [DRY-RUN] ✓ Form + PDF ready: {short_tag}")
            return f"DRY_RUN://{self.CREATE_URL}"

        # 4. Click Submit new thread & detect navigation (same tab, new tab, or existing tab redirect)
        submit_btn = page.locator(
            "input[type='submit'][value*='Submit new thread' i], button:has-text('Submit new thread')"
        ).first
        submit_btn.wait_for(state="visible", timeout=10000)
        known_urls = {id(p): p.url for p in page.context.pages}
        submit_btn.click()
        log("  Clicked Submit new thread — waiting for posted thread ...")

        target_page = None
        deadline = time.monotonic() + 45.0
        while time.monotonic() < deadline:
            for p in page.context.pages:
                cur_url = p.url
                prev_url = known_urls.get(id(p))
                if "showthread.php" in cur_url and "ultimate-guitar.com" in cur_url:
                    if prev_url is None or cur_url != prev_url:
                        target_page = p
                        break
            if target_page is not None:
                break
            time.sleep(0.5)

        if target_page is None:
            for err_sel in (".alert-danger", ".error-message", ".has-error .help-block"):
                try:
                    loc = page.locator(err_sel).first
                    if loc.is_visible():
                        txt = loc.inner_text(timeout=1500).strip()
                        if txt:
                            raise RuntimeError(f"UG error: {txt[:200]}")
                except RuntimeError:
                    raise
                except Exception:
                    pass
            raise RuntimeError("Stayed on /thread/create — check Chrome window for forum error or CAPTCHA")

        target_page.wait_for_load_state("domcontentloaded", timeout=15000)
        time.sleep(1.5)

        # 5. Find PDF attachment link under Attachments:, open it, and save its live URL
        att_url = target_page.evaluate("""() => {
            const links = Array.from(document.querySelectorAll("a[href*='/attachment/'], a[href$='.pdf']"));
            const match = links.find(a => a.href && !a.href.includes('create') && !a.href.includes('delete'));
            return match ? match.href : "";
        }""")
        if not att_url:
            raise RuntimeError(f"PDF attachment link not found on {target_page.url}")

        try:
            target_page.goto(att_url, wait_until="domcontentloaded", timeout=15000)
            time.sleep(1.0)
            if target_page.url and target_page.url.startswith("http") and "showthread.php" not in target_page.url:
                return target_page.url
        except Exception:
            pass

        return att_url

