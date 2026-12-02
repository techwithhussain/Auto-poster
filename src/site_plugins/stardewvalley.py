"""Stardew Valley Forums (XenForo) plugin with 10-PDF batch upload & attachment URL extraction."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Callable

from src.config import PostItem
from src.pdf_generator import create_pdf_from_post
from src.site_plugins import SiteInfo

ROOT = Path(__file__).resolve().parent.parent.parent
PDF_OUTPUT_DIR = ROOT / "generated_pdfs"
BATCH_SIZE = 10


class StardewValleyForumPlugin:
    """Generates PDFs from Doc tabs, uploads up to 10 PDFs at once, and extracts each PDF's live URL."""

    info = SiteInfo(
        key="stardew_forum",
        display_name="Stardew Valley Forum (10x PDF Upload)",
        login_url="https://forums.stardewvalley.net/login/",
        chrome_profile_dir=r"C:\ChromeDebugStardew",
        default_delay=15.0,
        notes="Uploads up to 10 generated PDFs together and saves each PDF's attachment URL.",
    )

    POST_THREAD_URL = "https://forums.stardewvalley.net/forums/game-discussion.8/post-thread"

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        page.goto(self.POST_THREAD_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)

        title_loc = page.locator("textarea[name='title'], input[name='title']").first
        if title_loc.is_visible():
            log("✓ Logged in to Stardew Valley Forum!")
            return

        email = os.getenv("STARDEW_EMAIL", "docsstudio07@gmail.com").strip()
        password = os.getenv("STARDEW_PASSWORD", "qwerty7@@").strip()
        if email and password:
            log("Not logged in — attempting XenForo login ...")
            try:
                page.goto(self.info.login_url, wait_until="domcontentloaded", timeout=25000)
                time.sleep(1.5)
                login_input = page.locator("input[name='login']").first
                pass_input = page.locator("input[name='password']").first
                if login_input.is_visible():
                    login_input.fill(email)
                    pass_input.fill(password)
                    submit_btn = page.locator("button[type='submit']:has-text('Log in'), button.button--icon--login").first
                    submit_btn.click()
                    time.sleep(3)
            except Exception as exc:
                log(f"[!] Auto-login issue: {exc}")

        page.goto(self.POST_THREAD_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)
        if not page.locator("textarea[name='title'], input[name='title']").first.is_visible():
            log("⚠️  Please complete login in Chrome (waiting up to 45s) ...")
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                time.sleep(2)
                if page.locator("textarea[name='title'], input[name='title']").first.is_visible():
                    break

        if not page.locator("textarea[name='title'], input[name='title']").first.is_visible():
            raise RuntimeError("Not logged in to Stardew Valley Forum — log in inside Chrome first")

        log("✓ Logged in to Stardew Valley Forum!")

    @staticmethod
    def _extract_attachment_urls(page) -> list[tuple[str, str]]:
        """Return list of (link_text_or_filename, absolute_url) for all uploaded attachments."""
        return page.evaluate("""() => {
            const links = Array.from(document.querySelectorAll("a[href*='/attachments/']"));
            const seen = new Set();
            const out = [];
            for (const a of links) {
                const href = a.href;
                if (!href || seen.has(href)) continue;
                seen.add(href);
                const container = a.closest(".attachment, .file, li") || a.parentElement;
                const label = (container ? container.innerText : a.innerText || "").trim();
                out.push([label, href]);
            }
            return out;
        }""")

    def _upload_pdfs(self, page, pdf_paths: list[Path], log: Callable[[str], None]) -> None:
        files_str = [str(p) for p in pdf_paths]
        attached = False
        attach_btn = page.locator("a.js-attachmentUpload, button:has-text('Attach files'), a:has-text('Attach files')").first
        if attach_btn.is_visible():
            try:
                with page.expect_file_chooser(timeout=8000) as fc_info:
                    attach_btn.click()
                fc_info.value.set_files(files_str)
                attached = True
            except Exception:
                pass

        if not attached:
            file_input = page.locator("input[type='file']").first
            file_input.set_input_files(files_str)

        log(f"  ⏳ Uploading {len(pdf_paths)} PDF(s) ...")
        deadline = time.monotonic() + max(25.0, len(pdf_paths) * 8.0)
        while time.monotonic() < deadline:
            time.sleep(1.0)
            uploading = page.locator(".file-progress:visible, .is-uploading").count()
            if uploading == 0:
                break

        for err_sel in (".overlay-content .blockMessage--error", ".flashMessage--error", ".blockMessage--error"):
            try:
                err_loc = page.locator(err_sel).first
                if err_loc.is_visible():
                    err_txt = err_loc.inner_text(timeout=1500).strip()
                    if err_txt:
                        raise RuntimeError(f"Attachment upload error: {err_txt}")
            except RuntimeError:
                raise
            except Exception:
                pass

    def post_batch(
        self,
        page,
        items: list[PostItem],
        dry_run: bool,
        delay: float,
        stop_event,
        log: Callable[[str], None],
        on_result: Callable[[PostItem, str, str], None],
    ) -> None:
        """Upload items in batches of 10 PDFs and report each PDF's own attachment URL."""
        total = len(items)
        for batch_start in range(0, total, BATCH_SIZE):
            if stop_event.is_set():
                log("⏹ Stopped by user.")
                break

            batch = items[batch_start : batch_start + BATCH_SIZE]
            log(f"\n📦 Batch: {len(batch)} PDF(s) ({batch_start + 1} to {batch_start + len(batch)} of {total})")

            pdf_paths: list[Path] = []
            for item in batch:
                p = create_pdf_from_post(
                    title=item.title,
                    body=item.description,
                    output_dir=PDF_OUTPUT_DIR,
                    prefix=item.tab_name,
                )
                pdf_paths.append(p)
                log(f"  📄 PDF ready: {p.name}")

            try:
                page.goto(self.POST_THREAD_URL, wait_until="domcontentloaded", timeout=30000)
                time.sleep(2)
                title_loc = page.locator("textarea[name='title'], input[name='title']").first
                if not title_loc.is_visible():
                    self.ensure_logged_in(page, log)
                    page.goto(self.POST_THREAD_URL, wait_until="domcontentloaded", timeout=30000)
                    time.sleep(2)
                    title_loc = page.locator("textarea[name='title'], input[name='title']").first

                title_loc.wait_for(state="visible", timeout=15000)
                title_loc.click()
                title_loc.fill(batch[0].title[:150])
                time.sleep(0.3)

                body_summary = "\n".join(f"- {it.title}" for it in batch)
                editor = page.locator("div.fr-element.fr-view[contenteditable='true'], div[contenteditable='true']").first
                if editor.is_visible():
                    editor.click()
                    editor.fill(body_summary)
                else:
                    ta = page.locator("textarea[name='message']").first
                    if ta.is_visible():
                        ta.fill(body_summary)

                self._upload_pdfs(page, pdf_paths, log)

                att_pairs = self._extract_attachment_urls(page)
                log(f"  ✓ Found {len(att_pairs)} attachment link(s) on page")

                if dry_run:
                    for idx_b, item in enumerate(batch):
                        matched_url = att_pairs[idx_b][1] if idx_b < len(att_pairs) else f"DRY_RUN://{pdf_paths[idx_b].name}"
                        on_result(item, matched_url, "DRY_RUN")
                        log(f"  [DRY-RUN] {item.tab_name} -> {matched_url}")
                else:
                    submit_btn = page.locator(
                        "button[type='submit']:has-text('Post thread'), button.button--primary:has-text('Post thread')"
                    ).first
                    if submit_btn.is_visible():
                        submit_btn.click()
                        log("  Clicked Post thread — finalizing PDF URLs ...")
                        deadline = time.monotonic() + 25.0
                        while "/post-thread" in page.url and time.monotonic() < deadline:
                            time.sleep(0.5)
                        time.sleep(1.5)
                        posted_pairs = self._extract_attachment_urls(page)
                        if len(posted_pairs) >= len(batch):
                            att_pairs = posted_pairs

                    for idx_b, (item, pdf_p) in enumerate(zip(batch, pdf_paths)):
                        pdf_url = ""
                        for label, href in att_pairs:
                            if pdf_p.name.lower() in label.lower() or pdf_p.stem.lower() in label.lower():
                                pdf_url = href
                                break
                        if not pdf_url and idx_b < len(att_pairs):
                            pdf_url = att_pairs[idx_b][1]

                        if pdf_url:
                            on_result(item, pdf_url, "POSTED")
                            log(f"  ✓ {item.tab_name} PDF URL -> {pdf_url}")
                        else:
                            on_result(item, "", "FAILED: Attachment URL not found")
                            log(f"  ✗ {item.tab_name}: Attachment URL not found")

            except Exception as exc:
                log(f"  ✗ Batch failed: {exc}")
                for item in batch:
                    on_result(item, "", f"FAILED: {exc}")

            if batch_start + BATCH_SIZE < total and delay > 0 and not dry_run:
                log(f"  ⏳ Waiting {delay:.0f}s before next batch ...")
                for _ in range(int(delay * 2)):
                    if stop_event.is_set():
                        break
                    time.sleep(0.5)

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        """Single-item fallback."""
        captured: list[str] = []

        class _DummyStop:
            @staticmethod
            def is_set() -> bool:
                return False

        self.post_batch(
            page=page,
            items=[item],
            dry_run=dry_run,
            delay=0.0,
            stop_event=_DummyStop(),
            log=log,
            on_result=lambda _it, url, _st: captured.append(url),
        )
        if not captured or not captured[0]:
            raise RuntimeError("Failed to upload PDF and extract URL")
        return captured[0]
