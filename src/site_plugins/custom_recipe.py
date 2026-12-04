"""Resilient replay plugin for user-recorded custom website recipes."""

from __future__ import annotations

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
            # 1. Try main page (never match bare 'body' on outer page)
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
            # 2. Try child iframes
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
        loc.scroll_into_view_if_needed()
        loc.click()
        time.sleep(0.2)
        try:
            loc.fill(text)
        except Exception:
            loc.press("Control+a")
            loc.press("Backspace")
            time.sleep(0.15)
            page.keyboard.insert_text(text)

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        page.goto(self.recipe.post_url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

        known_urls: dict[int, str] = {id(p): p.url for p in page.context.pages}
        total_steps = len(self.recipe.steps)
        submitted = False

        for idx, step in enumerate(self.recipe.steps, start=1):
            is_last_click = idx == total_steps and step.action == "click"
            if dry_run and is_last_click:
                log(f"  [DRY-RUN] Skipping final click ({step.label})")
                return f"DRY_RUN://{self.recipe.post_url}"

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
            elif step.action == "upload_pdf":
                loc = self._find_locator(page, step, require_visible=False)
                pdf_path = create_pdf_from_post(
                    title=item.title,
                    body=item.description,
                    output_dir=PDF_OUTPUT_DIR,
                    prefix=item.tab_name,
                )
                loc.set_input_files(str(pdf_path))
                time.sleep(3)
                log(f"  ✓ Uploaded PDF: {pdf_path.name}")
            elif step.action == "click":
                loc = self._find_locator(page, step, require_visible=True)
                if is_last_click:
                    known_urls = {id(p): p.url for p in page.context.pages}
                    submitted = True
                loc.click()
                time.sleep(1.0)
                log(f"  ✓ {step.label}")

        # Detect navigation across same tab, new tab, or existing tab
        target_page = page
        if submitted:
            start_url = self.recipe.post_url.rstrip("/")
            deadline = time.monotonic() + 45.0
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
                att_url = target_page.evaluate("""() => {
                    const links = Array.from(document.querySelectorAll("a[href*='/attachment/'], a[href$='.pdf']"));
                    const match = links.find(a => a.href && !a.href.includes('create') && !a.href.includes('delete'));
                    return match ? match.href : "";
                }""")
                if att_url:
                    return att_url
            except Exception:
                pass

        if target_page.url.rstrip("/") == self.recipe.post_url.rstrip("/"):
            raise RuntimeError(
                f"Form stayed on {target_page.url} — check required fields (Guest Name / Login / CAPTCHA) in Chrome"
            )

        return target_page.url
