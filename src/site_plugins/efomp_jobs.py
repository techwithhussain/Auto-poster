"""EFOMP Jobs PDF Upload plugin (https://www.efomp.org/index.php?r=jobs/add).

No login needed. The job-application form has a Fine Uploader "Attachments" widget that
uploads each file to a SEPARATE endpoint (/index.php?r=upload/UploadFile) the moment it is
selected — independent of the form's final submit. After each upload the page stores the
file's UUID + name in hidden fields, and the file is publicly served at:

    https://www.efomp.org/uploads/<uuid>/<filename>

This plugin uploads the PDF(s) through that widget and builds that live URL. To keep the URL
SHORT, every file is uploaded under a short, clean name (no spaces/emojis), so the link looks
like  https://www.efomp.org/uploads/<uuid>/001_Emirates_Schedule_Change.pdf

IMPORTANT: the final "Save" (submit job application) button is protected by Cloudflare
Turnstile (a CAPTCHA / bot check). This plugin NEVER clicks Save and never touches Turnstile —
it only uploads files and reads the resulting live URLs (the manual "upload -> copy link" flow).
"""

from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from src.config import PostItem
from src.pdf_generator import create_pdf_from_post
from src.site_plugins import SiteInfo

ROOT = Path(__file__).resolve().parent.parent.parent
PDF_OUTPUT_DIR = ROOT / "generated_pdfs"
STAGING_DIR = PDF_OUTPUT_DIR / "_efomp_upload"
BATCH_SIZE = 15


class EfompJobsPlugin:
    """Uploads PDFs (15 per batch) to the EFOMP job Attachments box and returns each live URL."""

    info = SiteInfo(
        key="efomp_jobs",
        display_name="EFOMP Jobs (PDF Upload)",
        login_url="https://www.efomp.org/index.php?r=jobs%2Fadd",
        chrome_profile_dir=r"C:\ChromeDebugEfomp",
        default_delay=6.0,
        notes="No login needed! Uploads PDFs (15 at a time) to the EFOMP jobs Attachments box & builds each short live URL. Never submits the job form (Cloudflare-protected).",
    )

    ADD_URL = "https://www.efomp.org/index.php?r=jobs%2Fadd"
    BASE = "https://www.efomp.org"
    UPLOAD_ENDPOINT = "upload/UploadFile"
    ATTACH_FILE_INPUT = '#study-fine-uploader-files input[type="file"][name="qqfile"]'

    # ── PDF name/helpers ──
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

    def _upload_name(self, item: PostItem) -> str:
        """Short, clean filename used for the upload (keeps the live URL short)."""
        return f"{self._short_pdf_stem(item.tab_name, item.title)}.pdf"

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

    def _stage_for_upload(self, item: PostItem) -> tuple[Path, str]:
        """Return (path_to_upload, upload_name) with a short, clean name for a short URL."""
        pdf_path = self._resolve_pdf_for_item(item)
        upload_name = self._upload_name(item)
        if pdf_path.name == upload_name:
            return pdf_path, upload_name
        STAGING_DIR.mkdir(parents=True, exist_ok=True)
        dst = STAGING_DIR / upload_name
        try:
            shutil.copyfile(pdf_path, dst)
        except Exception:
            return pdf_path, pdf_path.name
        return dst, upload_name

    def _build_url(self, uuid: str, upload_name: str) -> str:
        # A freshly uploaded (not form-saved) file is served from /uploads/tmp/<uuid>/<name>.
        # (The permanent /uploads/<uuid>/ path only appears after the job form is saved, which
        #  is Cloudflare-protected and moderated — out of scope for this upload-only plugin.)
        # Spaces -> %20, but '&' is left raw in the path to match EFOMP's own links.
        return f"{self.BASE}/uploads/tmp/{uuid}/{quote(upload_name, safe='&')}"

    def _ensure_form_ready(self, page, force: bool = False) -> None:
        if force or "jobs" not in (page.url or "") or "add" not in (page.url or ""):
            page.goto(self.ADD_URL, wait_until="domcontentloaded", timeout=25000)
            time.sleep(1.0)
        page.locator(self.ATTACH_FILE_INPUT).first.wait_for(state="attached", timeout=15000)

    def _collect_uploaded(self, page) -> dict[str, str]:
        """Read {uploadName: uuid} from the hidden fields the uploader adds on success."""
        try:
            pairs = page.eval_on_selector_all(
                "#study-fine-uploader-files li",
                """els => els.map(li => {
                    const id = li.querySelector('input[name^="attachID"]');
                    const nm = li.querySelector('input[name^="attachName"]');
                    return (id && nm && id.value && nm.value) ? {uuid: id.value, name: nm.value} : null;
                }).filter(Boolean)""",
            )
        except Exception:
            pairs = []
        return {p["name"]: p["uuid"] for p in pairs if isinstance(p, dict)}

    def _check_upload_error(self, page) -> None:
        try:
            fail = page.locator("#study-fine-uploader-files li.qq-upload-fail").first
            if fail.is_visible():
                txt = (fail.inner_text(timeout=800) or "").strip()
                raise RuntimeError(f"EFOMP rejected the upload: {txt[:160]}")
        except RuntimeError:
            raise
        except Exception:
            pass

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        self._ensure_form_ready(page)
        log("✓ EFOMP jobs form ready (no login needed)!")

    # ── single ──
    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        upload_path, upload_name = self._stage_for_upload(item)
        log(f"  📄 PDF ready: {upload_name}")

        if dry_run:
            log(f"  [DRY-RUN] ✓ Would upload {upload_name} (no form submit)")
            return f"DRY_RUN://{self.BASE}/uploads/tmp/<uuid>/{upload_name}"

        self._ensure_form_ready(page, force=True)
        page.locator(self.ATTACH_FILE_INPUT).first.set_input_files(str(upload_path))
        log("  ⏳ Uploading PDF to EFOMP Attachments (no form submit) ...")

        deadline = time.monotonic() + 60.0
        while time.monotonic() < deadline:
            uuid = self._collect_uploaded(page).get(upload_name)
            if uuid:
                return self._build_url(uuid, upload_name)
            self._check_upload_error(page)
            time.sleep(0.5)
        raise RuntimeError("PDF upload did not complete within 60s (no UUID returned)")

    # ── batch of 15 ──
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
        total = len(items)
        for start in range(0, total, BATCH_SIZE):
            if stop_event.is_set():
                log("⏹ Stopped by user.")
                break

            batch = items[start : start + BATCH_SIZE]
            log(f"\n📦 Batch: {len(batch)} PDF(s) ({start + 1} to {start + len(batch)} of {total})")

            staged: list[tuple[PostItem, Path, str]] = []
            for it in batch:
                up_path, up_name = self._stage_for_upload(it)
                staged.append((it, up_path, up_name))
                log(f"  📄 PDF ready: {up_name}")

            if dry_run:
                for it, _p, up_name in staged:
                    url = f"DRY_RUN://{self.BASE}/uploads/tmp/<uuid>/{up_name}"
                    log(f"  [DRY-RUN] ✓ {it.tab_name} -> {up_name}")
                    on_result(it, url, "DRY_RUN")
                continue

            try:
                self._ensure_form_ready(page, force=True)
                page.locator(self.ATTACH_FILE_INPUT).first.set_input_files([str(p) for _it, p, _n in staged])
                log(f"  ⏳ Uploading {len(batch)} PDF(s) to EFOMP (no form submit) ...")
            except Exception as exc:
                log(f"  ✗ Batch upload could not start: {exc}")
                for it, _p, _n in staged:
                    on_result(it, "", f"FAILED: {exc}")
                continue

            # Wait for all files in this batch to finish (hidden UUID fields appear).
            want = {up_name for _it, _p, up_name in staged}
            found: dict[str, str] = {}
            deadline = time.monotonic() + max(60.0, 8.0 * len(batch))
            while time.monotonic() < deadline and not want.issubset(set(found)):
                if stop_event.is_set():
                    break
                found = self._collect_uploaded(page)
                try:
                    self._check_upload_error(page)
                except Exception as exc:
                    log(f"  ⚠ {exc}")
                    break
                time.sleep(0.6)

            for it, _p, up_name in staged:
                uuid = found.get(up_name)
                if uuid:
                    url = self._build_url(uuid, up_name)
                    log(f"  ✓ {it.tab_name} -> {url}")
                    on_result(it, url, "POSTED")
                else:
                    log(f"  ✗ {it.tab_name}: upload did not return a UUID")
                    on_result(it, "", "FAILED: no UUID returned")

            if start + BATCH_SIZE < total and not stop_event.is_set() and delay > 0:
                log(f"  ⏳ Waiting {int(delay)}s before next batch ...")
                for _ in range(int(delay * 2)):
                    if stop_event.is_set():
                        break
                    time.sleep(0.5)
