"""Resilient replay plugin for user-recorded custom website recipes."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Callable

from src.config import PostItem
from src.notifier import play_alert_sound
from src.pdf_generator import create_pdf_from_post
from src.recorder import RecordedStep, SiteRecipe
from src.site_plugins import SiteInfo

ROOT = Path(__file__).resolve().parent.parent.parent
PDF_OUTPUT_DIR = ROOT / "generated_pdfs"


class RecordedSitePlugin:
    """Replays a recorded `SiteRecipe` on any website via Chrome CDP."""

    def __init__(self, recipe: SiteRecipe) -> None:
        self.recipe = recipe
        self.info = SiteInfo(
            key=recipe.key,
            display_name=f"{recipe.display_name} (Recorded)",
            login_url=recipe.login_url,
            chrome_profile_dir=rf"C:\ChromeDebug_{recipe.key}",
            default_delay=15.0,
            notes=f"Recorded recipe for {recipe.post_url}",
        )

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        page.goto(self.recipe.post_url, wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)
        if "login" in page.url.lower() or "sign-in" in page.url.lower():
            play_alert_sound()
            log(f"⚠️  Please log in to {self.recipe.display_name} in Chrome (waiting up to 45s) ...")
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                time.sleep(2)
                if "login" not in page.url.lower() and "sign-in" not in page.url.lower():
                    break
        if "login" in page.url.lower() or "sign-in" in page.url.lower():
            raise RuntimeError(f"Not logged in on {self.recipe.display_name} — please log in inside Chrome first")
        log(f"✓ Ready on {self.recipe.display_name}")

    @staticmethod
    def _find_locator(page, step: RecordedStep, require_visible: bool = True, timeout: float = 15.0):
        """Try every fallback selector on main frame, then child frames."""
        selectors = step.all_selectors()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for sel in selectors:
                if sel.strip().lower() == "body":
                    continue
                try:
                    loc = page.locator(sel).first
                    if not require_visible:
                        if loc.count() > 0:
                            return loc
                    elif loc.is_visible():
                        return loc
                except Exception:
                    continue
            for frame in page.frames[1:]:
                for sel in selectors:
                    try:
                        if sel.strip().lower() == "body":
                            is_ed = frame.evaluate(
                                "() => !!(document.body && (document.body.isContentEditable || document.designMode === 'on'))"
                            )
                            if not is_ed:
                                continue
                        loc = frame.locator(sel).first
                        if not require_visible:
                            if loc.count() > 0:
                                return loc
                        elif loc.is_visible():
                            return loc
                    except Exception:
                        continue
            time.sleep(0.4)
        raise RuntimeError(f"Element not found for step '{step.label}' (tried: {selectors[:3]})")

    @staticmethod
    def _fill_element(page, loc, text: str) -> None:
        """Fill input/textarea or rich-text editor cleanly without selecting outer page."""
        for attempt in range(2):
            try:
                loc.scroll_into_view_if_needed(timeout=5000)
                loc.click(timeout=5000)
                break
            except Exception:
                if attempt == 1:
                    loc.click(force=True)
                time.sleep(0.6)
        time.sleep(0.2)
        try:
            loc.fill(text)
            return
        except Exception:
            pass

        loc.press("Control+a")
        loc.press("Backspace")
        time.sleep(0.15)
        try:
            loc.evaluate(
                """(el, val) => {
                el.focus();
                document.execCommand('insertText', false, val);
            }""",
                text,
            )
        except Exception:
            page.keyboard.insert_text(text)

    @staticmethod
    def _resolve_pdf_for_item(item: PostItem) -> Path:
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

    @staticmethod
    def _extract_attachment_urls(page) -> list[str]:
        return page.evaluate("""() => {
            const links = Array.from(document.querySelectorAll("a[href*='/attachments/'], a[href*='/attachment/'], a[href$='.pdf']"));
            const seen = new Set();
            const out = [];
            for (const a of links) {
                const href = a.href || "";
                const low = href.toLowerCase();
                if (!href || low.includes('/upload') || low.includes('create') || low.includes('delete') || seen.has(href)) continue;
                seen.add(href);
                out.push(href);
            }
            return out;
        }""")

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        page.goto(self.recipe.post_url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

        before_atts = set(self._extract_attachment_urls(page))
        known_urls: dict[int, str] = {id(p): p.url for p in page.context.pages}
        total_steps = len(self.recipe.steps)
        submitted = False

        for idx, step in enumerate(self.recipe.steps, start=1):
            is_last_click = idx == total_steps and step.action == "click"
            if dry_run and is_last_click:
                log(f"  [DRY-RUN] Skipping final click ({step.label})")
                return f"DRY_RUN://{self.recipe.post_url}"

            # Skip clicking "Attach files" button if the very next step uploads directly to <input type="file">
            if step.action == "click" and idx < total_steps and self.recipe.steps[idx].action == "upload_pdf":
                low_lbl = (step.label or "").lower()
                if any(tok in low_lbl for tok in ("attach", "upload", "choose file", "browse")):
                    continue

            if step.action == "fill_title":
                loc = self._find_locator(page, step, require_visible=True)
                self._fill_element(page, loc, item.title)
                log(f"  ✓ Filled Title ({len(item.title)} chars)")
            elif step.action == "fill_content":
                loc = self._find_locator(page, step, require_visible=True)
                self._fill_element(page, loc, item.description)
                log(f"  ✓ Filled Content ({len(item.description):,} chars)")
            elif step.action == "fill_text":
                loc = self._find_locator(page, step, require_visible=True)
                self._fill_element(page, loc, step.value)
                log(f"  ✓ Filled '{step.value[:30]}'")
            elif step.action == "select_option":
                loc = self._find_locator(page, step, require_visible=True)
                try:
                    loc.select_option(value=step.value)
                except Exception:
                    loc.select_option(label=step.value)
                log(f"  ✓ Selected '{step.value[:30]}'")
            elif step.action == "check":
                loc = self._find_locator(page, step, require_visible=False)
                loc.check()
                log(f"  ✓ Checked {step.label}")
            elif step.action == "upload_pdf":
                loc = self._find_locator(page, step, require_visible=False)
                pdf_path = self._resolve_pdf_for_item(item)
                loc.set_input_files(str(pdf_path))
                deadline_up = time.monotonic() + 25.0
                while time.monotonic() < deadline_up:
                    time.sleep(1.0)
                    try:
                        if page.locator(".file-progress:visible, .is-uploading").count() == 0:
                            break
                    except Exception:
                        break
                log(f"  ✓ Uploaded PDF: {pdf_path.name}")
            elif step.action == "click":
                loc = self._find_locator(page, step, require_visible=True)
                if is_last_click:
                    known_urls = {id(p): p.url for p in page.context.pages}
                    submitted = True
                loc.scroll_into_view_if_needed()
                loc.click()
                time.sleep(1.0)
                log(f"  ✓ {step.label}")

        # Detect navigation across same tab, new tab, or AJAX attachment links
        target_page = page
        if submitted:
            start_url = self.recipe.post_url.rstrip("/")
            deadline = time.monotonic() + (10.0 if self.recipe.prefer_pdf_url else 35.0)
            captcha_notified = False
            found = False
            while time.monotonic() < deadline:
                for p in page.context.pages:
                    cur = p.url
                    prev = known_urls.get(id(p))
                    if cur.rstrip("/") != start_url and cur.startswith("http"):
                        if prev is None or cur != prev:
                            target_page = p
                            found = True
                            break
                if found:
                    break
                if self.recipe.prefer_pdf_url:
                    cur_atts = [u for u in self._extract_attachment_urls(page) if u not in before_atts]
                    if cur_atts:
                        return cur_atts[-1]
                if not captcha_notified:
                    try:
                        has_chal = page.locator("iframe[src*='recaptcha/api2/bframe'], iframe[src*='hcaptcha']").first.is_visible()
                        if has_chal:
                            captcha_notified = True
                            deadline = max(deadline, time.monotonic() + 60.0)
                            play_alert_sound()
                            log("  ⚠️ CAPTCHA challenge visible in Chrome — please solve it (waiting 60s) ...")
                    except Exception:
                        pass
                time.sleep(0.5)

        try:
            target_page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass
        time.sleep(1.0)

        if self.recipe.prefer_pdf_url:
            try:
                cur_atts = [u for u in self._extract_attachment_urls(target_page) if u not in before_atts]
                if cur_atts:
                    return cur_atts[-1]
                all_atts = self._extract_attachment_urls(target_page)
                if all_atts:
                    return all_atts[0]
            except Exception:
                pass

        return target_page.url
