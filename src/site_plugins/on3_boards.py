"""On3 / Rivals Boards (XenForo Profile Posts) plugin with batch PDF upload & attachment URL extraction."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Callable

from src.config import PostItem
from src.notifier import play_alert_sound
from src.pdf_generator import create_pdf_from_post
from src.site_plugins import SiteInfo

ROOT = Path(__file__).resolve().parent.parent.parent
PDF_OUTPUT_DIR = ROOT / "generated_pdfs"
BATCH_SIZE = 10


class On3BoardsPlugin:
    """Uploads PDFs to On3 Boards Profile Posts and extracts each PDF's live attachment URL."""

    info = SiteInfo(
        key="on3_boards",
        display_name="On3 Boards (PDF Upload)",
        login_url="https://www.on3.com/boards/login/",
        chrome_profile_dir=r"C:\ChromeDebugOn3",
        default_delay=15.0,
        notes="Log in to On3 Boards in Chrome; uploads PDFs on your Profile Posts & saves each PDF's live URL.",
    )

    BOARDS_HOME = "https://www.on3.com/boards/"

    def _find_profile_url(self, page) -> str:
        """Return the logged-in member's own profile URL on On3 Boards, or empty string if not logged in."""
        cur = page.url or ""
        if "/boards/members/" in cur and "/login" not in cur.lower():
            try:
                page.locator("div.fr-element.fr-view[contenteditable='true'], textarea[name='message']").first.wait_for(
                    state="visible", timeout=6000
                )
                return cur
            except Exception:
                pass

        # Visit /boards/account/ where XenForo always shows "Your profile" link for the signed-in user
        try:
            page.goto("https://www.on3.com/boards/account/", wait_until="domcontentloaded", timeout=25000)
            time.sleep(1.5)
            if "/login" in (page.url or "").lower():
                return ""
            href = page.evaluate("""() => {
                const links = Array.from(document.querySelectorAll("a[href*='/boards/members/']"));
                const own = links.find(a => /profile|your/i.test(a.innerText || "")) || links[0];
                return own ? own.href : "";
            }""")
            if href:
                return href.strip()
        except Exception:
            pass
        return ""

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        if "/boards/members/" not in (page.url or ""):
            page.goto(self.BOARDS_HOME, wait_until="domcontentloaded", timeout=25000)
            time.sleep(2)

        prof_url = self._find_profile_url(page)
        if not prof_url:
            play_alert_sound()
            log("⚠️  Please log in to On3 Boards in Chrome (waiting up to 45s) ...")
            if "/login" not in (page.url or "").lower():
                try:
                    page.goto(self.info.login_url, wait_until="domcontentloaded", timeout=25000)
                except Exception:
                    pass
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                time.sleep(2)
                prof_url = self._find_profile_url(page)
                if prof_url:
                    break

        if not prof_url:
            raise RuntimeError("Not logged in to On3 Boards — log in inside Chrome first")

        if page.url != prof_url:
            page.goto(prof_url, wait_until="domcontentloaded", timeout=25000)
            time.sleep(2)

        self._profile_url = prof_url
        log(f"✓ Logged in to On3 Boards ({prof_url})")

    @staticmethod
    def _extract_attachment_urls(page) -> list[tuple[str, str]]:
        """Return list of (label_or_filename, absolute_url) for all uploaded attachments."""
        return page.evaluate("""() => {
            const links = Array.from(document.querySelectorAll("a[href*='/attachments/']"));
            const seen = new Set();
            const out = [];
            for (const a of links) {
                const href = a.href;
                if (!href || href.includes('/attachments/upload') || seen.has(href)) continue;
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

    @staticmethod
    def _resolve_pdf_for_item(item: PostItem) -> Path:
        """Use existing local .pdf file if available from Local Folder mode, else generate one."""
        if item.tab_id.startswith("local:") and item.tab_name.lower().endswith(".pdf"):
            local_dir = os.getenv("LOCAL_FOLDER_PATH", "").strip()
            if local_dir:
                cand = Path(local_dir) / item.tab_name
                if cand.exists() and cand.is_file():
                    return cand
        return create_pdf_from_post(
            title=item.title,
            body=item.description,
            output_dir=PDF_OUTPUT_DIR,
            prefix=item.tab_name,
        )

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
        """Upload items in batches of up to 10 PDFs on On3 Profile Posts and save each PDF's live URL."""
        total = len(items)
        for batch_start in range(0, total, BATCH_SIZE):
            if stop_event.is_set():
                log("⏹ Stopped by user.")
                break

            batch = items[batch_start : batch_start + BATCH_SIZE]
            log(f"\n📦 Batch: {len(batch)} PDF(s) ({batch_start + 1} to {batch_start + len(batch)} of {total})")

            pdf_paths: list[Path] = []
            for item in batch:
                p = self._resolve_pdf_for_item(item)
                pdf_paths.append(p)
                log(f"  📄 PDF ready: {p.name}")

            try:
                target_url = getattr(self, "_profile_url", "") or self._find_profile_url(page)
                if not target_url:
                    self.ensure_logged_in(page, log)
                    target_url = getattr(self, "_profile_url", "")

                if page.url != target_url:
                    page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
                    time.sleep(2)

                before_urls = {href for _, href in self._extract_attachment_urls(page)}

                # On3 lazy-initializes Froala only after clicking the Write something placeholder / form
                form_loc = page.locator("form[action*='profile-posts'], .js-quickReply").first
                try:
                    form_loc.wait_for(state="attached", timeout=10000)
                    form_loc.scroll_into_view_if_needed()
                except Exception:
                    pass

                for trigger_sel in (
                    ".editorPlaceholder .input",
                    ".editorPlaceholder",
                    "span.u-muted:has-text('Update your status')",
                    "span.fr-placeholder",
                    "textarea[placeholder*='Update your status']",
                    "textarea[placeholder*='Write something']",
                    "textarea[name='message']",
                    "div.fr-element.fr-view[contenteditable='true']",
                ):
                    try:
                        trig = page.locator(trigger_sel).first
                        if trig.is_visible():
                            trig.click()
                            time.sleep(0.5)
                            break
                    except Exception:
                        pass

                editor = page.locator("div.fr-element.fr-view[contenteditable='true']").first
                ta = page.locator("textarea[name='message']").first
                # On3 Profile Posts enforces a strict 420-character message limit!
                short_titles = "; ".join(it.title[:45] for it in batch[:5])
                body_summary = (f"Guides: {short_titles}")[:380]

                try:
                    editor.wait_for(state="visible", timeout=10000)
                except Exception:
                    pass

                if editor.is_visible():
                    editor.scroll_into_view_if_needed()
                    editor.click()
                    time.sleep(0.3)
                    editor.fill(body_summary)
                elif ta.is_visible():
                    ta.click()
                    ta.fill(body_summary)
                else:
                    raise RuntimeError("Profile post editor ('Write something...') not visible — check login")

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
                        "button.button--primary:has-text('Post'), button[type='submit']:has-text('Post')"
                    ).first
                    if submit_btn.is_visible():
                        submit_btn.click()
                        log("  Clicked Post — finalizing PDF URLs ...")
                        time.sleep(3.5)
                        for err_sel in (".overlay-content .blockMessage--error", ".flashMessage--error", ".blockMessage--error"):
                            try:
                                err_loc = page.locator(err_sel).first
                                if err_loc.is_visible():
                                    err_txt = err_loc.inner_text(timeout=1500).strip()
                                    if err_txt:
                                        raise RuntimeError(f"On3 post error: {err_txt}")
                            except RuntimeError:
                                raise
                            except Exception:
                                pass
                        # Prefer pre-submit URLs that include ?hash=... (direct PDF download without login)
                        hash_pairs = [(lbl, u) for lbl, u in att_pairs if "?hash=" in u and u not in before_urls]
                        if len(hash_pairs) >= len(batch):
                            att_pairs = hash_pairs
                        else:
                            posted_pairs = self._extract_attachment_urls(page)
                            new_pairs = [(lbl, u) for lbl, u in posted_pairs if u not in before_urls]
                            if len(new_pairs) >= len(batch):
                                att_pairs = new_pairs
                            elif posted_pairs:
                                att_pairs = [p for p in posted_pairs if p[1] not in before_urls] or posted_pairs

                    for idx_b, (item, pdf_p) in enumerate(zip(batch, pdf_paths)):
                        pdf_url = ""
                        slug_hint = pdf_p.stem.lower().replace(" ", "-").replace("_", "-")[:18]
                        for label, href in att_pairs:
                            low_h = href.lower()
                            if (
                                pdf_p.name.lower() in label.lower()
                                or pdf_p.stem.lower() in label.lower()
                                or (slug_hint and slug_hint in low_h)
                            ):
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

