"""Archive.org PDF Upload plugin (https://archive.org/upload)."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from src.config import PostItem
from src.notifier import play_alert_sound
from src.pdf_generator import create_pdf_from_post
from src.site_plugins import SiteInfo
from src.site_plugins.instagram import IMAGE_EXTENSIONS, _natural_sort_key

ROOT = Path(__file__).resolve().parent.parent.parent
PDF_OUTPUT_DIR = ROOT / "generated_pdfs"
BATCH_SIZE = 10


class ArchiveOrgPlugin:
    """Uploads PDFs (up to 10 per item) to archive.org/upload & saves each PDF's live URL."""

    info = SiteInfo(
        key="archive_org",
        display_name="Archive.org (PDF Upload)",
        login_url="https://archive.org/account/login",
        chrome_profile_dir=r"C:\ChromeDebugArchiveOrg",
        default_delay=10.0,
        notes="Sign in once to Archive.org in Chrome; uploads 10 PDFs per item & saves each PDF's live URL.",
    )

    UPLOAD_URL = "https://archive.org/upload"

    def _short_pdf_stem(self, tab_name: str, title: str) -> str:
        clean_title = re.sub(r"^\s*\d*\s*(?:\{\{.*?\}\}|\[.*?\]|【.*?】|\(.*?\))\s*", "", title or "")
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

    def _resolve_optional_images(self) -> list[Path]:
        raw = os.getenv("ARCHIVE_PDF_IMAGE_PATH", "").strip().strip('"')
        if not raw:
            return []
        p = Path(raw)
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS:
            return [p]
        if p.is_dir():
            return sorted(
                [f for f in p.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS],
                key=_natural_sort_key,
            )
        return []

    def _resolve_pdf_for_item(self, item: PostItem, pdf_index: int = 0) -> Path:
        if item.tab_id.startswith("local:"):
            local_folder = os.getenv("LOCAL_FOLDER_PATH", "").strip()
            if local_folder:
                candidate = Path(local_folder) / item.tab_name
                if candidate.is_file() and candidate.suffix.lower() == ".pdf":
                    return candidate
        images = self._resolve_optional_images()
        chosen_img = images[pdf_index % len(images)] if images else None
        return create_pdf_from_post(
            item.title,
            item.description,
            PDF_OUTPUT_DIR,
            filename_override=self._short_pdf_stem(item.tab_name, item.title),
            image_path=chosen_img,
        )

    def _is_logged_in(self, page) -> bool:
        try:
            if page.locator('button:has-text("Choose files to upload"), button:has-text("Select files to add")').first.is_visible():
                return True
            if page.locator('input[type="file"]').count() > 0 and not page.locator('text=/You must be logged in to upload/i').first.is_visible():
                return True
        except Exception:
            pass
        return False

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify Archive.org login in Chrome; wait for manual sign-in if needed."""
        page.goto(self.UPLOAD_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(1.5)
        if self._is_logged_in(page):
            log("✓ Logged in to Archive.org!")
            return

        play_alert_sound()
        log("🔐 Please log in to Archive.org in Chrome (waiting up to 90s) ...")
        login_link = page.locator('a[href*="/account/login"], a[href*="/login"]').first
        if login_link.is_visible():
            try:
                login_link.click()
            except Exception:
                pass

        deadline = time.monotonic() + 90.0
        while time.monotonic() < deadline:
            time.sleep(1.5)
            try:
                if "archive.org" in (page.url or "") and "/login" not in (page.url or ""):
                    if self._is_logged_in(page):
                        log("✓ Logged in to Archive.org!")
                        return
                    page.goto(self.UPLOAD_URL, wait_until="domcontentloaded", timeout=20000)
                    time.sleep(1.2)
                    if self._is_logged_in(page):
                        log("✓ Logged in to Archive.org!")
                        return
            except Exception:
                pass

        raise RuntimeError("Not logged in to Archive.org — please sign in inside Chrome first")

    def _build_subject_tags(self, item: PostItem) -> str:
        if item.tags:
            cleaned = [t.lstrip("#").strip() for t in item.tags if t.strip()]
            if cleaned:
                return ", ".join(cleaned[:5])
        words = [w for w in re.findall(r"[A-Za-z]{3,}", item.title or "") if w.lower() not in {"the", "and", "for", "your", "when", "what"}]
        if words:
            return ", ".join(dict.fromkeys(w.lower() for w in words[:4]))
        return "document, guide, information"

    def _fill_metadata_row(self, page, placeholder_text: str, row_label: str, value: str) -> None:
        row_btn = page.get_by_role("button", name=re.compile(row_label, re.I)).first
        trigger = page.locator(f'text="{placeholder_text}"').first
        target = trigger if trigger.is_visible() else row_btn
        target.wait_for(state="visible", timeout=10000)
        target.scroll_into_view_if_needed()
        target.click()
        time.sleep(0.3)

        # Archive.org reveals an inline input/textarea when the row is clicked
        active_field = page.locator(
            'textarea:focus, input[type="text"]:focus, '
            'div:has(> textarea):visible textarea, '
            'div:has(> input[type="text"]):visible input[type="text"]'
        ).first
        if active_field.is_visible():
            active_field.fill(value)
        else:
            page.keyboard.insert_text(value)
        time.sleep(0.2)
        # Click heading to commit inline edit without accidentally opening the next row
        try:
            page.locator('h3:has-text("Required Information")').first.click()
        except Exception:
            page.keyboard.press("Escape")
        time.sleep(0.3)

    def _wait_for_upload_result(self, page) -> str:
        """Wait for /details/<identifier> URL or raise immediately on Archive.org error modal."""
        deadline = time.monotonic() + 240.0
        while "/details/" not in (page.url or "") and time.monotonic() < deadline:
            for err_sel in (
                'text=/400 Bad Data|BadContent|pdf file looks like spam|There is a network problem/i',
                ".alert-danger",
                "#upload_error",
            ):
                try:
                    err = page.locator(err_sel).first
                    if err.is_visible():
                        modal = page.locator('#upload_error, .modal-body, .ui-dialog-content').first
                        txt = (modal.inner_text(timeout=1000) if modal.is_visible() else err.inner_text(timeout=1000)).strip()
                        if txt:
                            raise RuntimeError(f"Archive.org rejected upload: {txt[:220]}")
                except RuntimeError:
                    raise
                except Exception:
                    pass
            time.sleep(0.8)

        if "/details/" in (page.url or ""):
            return page.url
        raise RuntimeError("Archive.org upload timed out after 4m waiting for /details/ URL — check Chrome")

    def _upload_files_to_item(
        self,
        page,
        pdf_paths: list[Path],
        title_hint: str,
        tags_text: str,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> list[str]:
        page.goto(self.UPLOAD_URL, wait_until="domcontentloaded", timeout=25000)
        time.sleep(1.5)
        if not self._is_logged_in(page):
            self.ensure_logged_in(page, log)

        file_paths_str = [str(p) for p in pdf_paths]
        file_input = page.locator('input[type="file"]').first
        if file_input.count() > 0:
            file_input.set_input_files(file_paths_str)
        else:
            choose_btn = page.get_by_role("button", name="Choose files to upload")
            choose_btn.wait_for(state="visible", timeout=10000)
            with page.expect_file_chooser(timeout=10000) as fc_info:
                choose_btn.click()
            fc_info.value.set_files(file_paths_str)

        create_btn = page.get_by_role("button", name="Upload and Create Your Item")
        create_btn.wait_for(state="visible", timeout=15000)

        clean_desc = re.sub(r"^\s*(?:\{\{.*?\}\}|\[.*?\]|【.*?】|\(.*?\))\s*", "", title_hint or "").strip()
        desc_text = f"{clean_desc or 'Document archive collection'} — PDF guide and reference documents."

        self._fill_metadata_row(page, "Add a description of the item page", "Description", desc_text[:400])
        self._fill_metadata_row(page, "Add keywords, separated by commas", "Subject Tags", tags_text)
        log(f"  ✍ Filled Description & Subject Tags ({tags_text})")

        if dry_run:
            log(f"  [DRY-RUN] ✓ Batch of {len(pdf_paths)} PDF(s) ready")
            return [f"DRY_RUN://{self.UPLOAD_URL}/{p.name}" for p in pdf_paths]

        deadline_btn = time.monotonic() + 10.0
        while time.monotonic() < deadline_btn:
            try:
                if create_btn.is_enabled():
                    break
            except Exception:
                pass
            time.sleep(0.3)

        create_btn.click()
        log(f"  ⏳ Uploading {len(pdf_paths)} PDF(s) to Archive.org — waiting for live URL ...")

        details_url = self._wait_for_upload_result(page)
        identifier = details_url.rstrip("/").split("/details/")[-1].split("?")[0].split("/")[0]
        return [f"https://archive.org/download/{identifier}/{quote(p.name)}" for p in pdf_paths]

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
        """Upload up to 10 PDFs per Archive.org item and report each PDF's live download URL."""
        total = len(items)
        for start in range(0, total, BATCH_SIZE):
            if stop_event.is_set():
                log("⏹ Stopped by user.")
                break

            batch = items[start : start + BATCH_SIZE]
            log(f"\n📦 Batch: {len(batch)} PDF(s) ({start + 1} to {start + len(batch)} of {total})")

            pdf_paths: list[Path] = []
            for offset, it in enumerate(batch):
                p = self._resolve_pdf_for_item(it, pdf_index=start + offset)
                pdf_paths.append(p)
                log(f"  📄 PDF ready: {p.name}")

            tags_text = self._build_subject_tags(batch[0])
            try:
                urls = self._upload_files_to_item(
                    page=page,
                    pdf_paths=pdf_paths,
                    title_hint=batch[0].title,
                    tags_text=tags_text,
                    dry_run=dry_run,
                    log=log,
                )
                status = "DRY_RUN" if dry_run else "POSTED"
                for it, live_url in zip(batch, urls):
                    log(f"  ✓ {it.tab_name} PDF URL -> {live_url}")
                    on_result(it, live_url, status)
            except Exception as exc:
                log(f"  ✗ Batch failed: {exc}")
                for it in batch:
                    on_result(it, "", f"FAILED: {exc}")

            if start + BATCH_SIZE < total and not stop_event.is_set() and delay > 0:
                log(f"  ⏳ Waiting {int(delay)}s before next batch ...")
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
        pdf_path = self._resolve_pdf_for_item(item)
        log(f"  📄 PDF ready: {pdf_path.name}")
        urls = self._upload_files_to_item(
            page=page,
            pdf_paths=[pdf_path],
            title_hint=item.title,
            tags_text=self._build_subject_tags(item),
            dry_run=dry_run,
            log=log,
        )
        return urls[0]

