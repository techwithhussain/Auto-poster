"""Playwright-based multi-site forum poster with session persistence."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from playwright.sync_api import (
    BrowserContext,
    Locator,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

from src.config import PostItem, PostResult, SiteProfile

_CAPTCHA_SELECTORS = [
    'iframe[src*="recaptcha"]',
    'iframe[src*="hcaptcha"]',
    'iframe[src*="challenges.cloudflare.com"]',
    ".g-recaptcha",
    ".cf-turnstile",
    "[data-sitekey]",
]


class AutomationBlockedError(RuntimeError):
    """Raised when a site presents a CAPTCHA or challenge in headless mode."""


def _find_first_visible(page: Page, selectors: list[str], timeout_ms: int = 3000) -> Locator | None:
    """Return the first visible locator matching any selector in order."""
    deadline = time.monotonic() + (timeout_ms / 1000.0)
    while True:
        for selector in selectors:
            group = page.locator(selector)
            try:
                count = min(group.count(), 5)
                for idx in range(count):
                    candidate = group.nth(idx)
                    if candidate.is_visible():
                        return candidate
            except Exception:
                continue
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.15)


def _has_captcha_or_challenge(page: Page) -> bool:
    for selector in _CAPTCHA_SELECTORS:
        try:
            if page.locator(selector).count() > 0:
                return True
        except Exception:
            continue
    return False


def _handle_challenge_if_present(page: Page, headed: bool) -> None:
    if not _has_captcha_or_challenge(page):
        return
    if not headed:
        raise AutomationBlockedError(
            "CAPTCHA/anti-bot verification detected. Re-run once with --headed --setup-login "
            "to complete verification manually and save the session."
        )
    print("\n[ACTION REQUIRED] CAPTCHA/verification detected in browser.")
    input("Complete it manually in the browser window, then press Enter to continue...")


def _is_login_page(page: Page, profile: SiteProfile) -> bool:
    if "/web/login" in page.url or "/login" in page.url:
        return True
    return _find_first_visible(page, profile.selectors["login_password"], timeout_ms=800) is not None


def _ensure_logged_in(page: Page, context: BrowserContext, profile: SiteProfile, session_file: Path, headed: bool) -> None:
    """Navigate to ask_url and log in automatically if redirected to login."""
    page.goto(profile.ask_url, wait_until="domcontentloaded", timeout=30000)
    _handle_challenge_if_present(page, headed)

    if not _is_login_page(page, profile):
        return

    if not profile.email or not profile.password:
        raise ValueError(
            f"Credentials missing for site {profile.key!r}. "
            "Set them in .env or pass --email and --password."
        )

    if "/login" not in page.url:
        page.goto(profile.login_url, wait_until="domcontentloaded", timeout=30000)
        _handle_challenge_if_present(page, headed)

    email_input = _find_first_visible(page, profile.selectors["login_email"], timeout_ms=8000)
    password_input = _find_first_visible(page, profile.selectors["login_password"], timeout_ms=5000)
    submit_btn = _find_first_visible(page, profile.selectors["login_submit"], timeout_ms=5000)
    if not (email_input and password_input and submit_btn):
        raise RuntimeError(f"Login form fields not found at {page.url}")

    email_input.fill(profile.email)
    password_input.fill(profile.password)
    try:
        submit_btn.click(timeout=5000)
        page.wait_for_load_state("domcontentloaded", timeout=30000)
        _handle_challenge_if_present(page, headed)
    except PlaywrightTimeoutError as exc:
        if not headed:
            raise AutomationBlockedError(
                "Login button could not be clicked automatically (blocked by an overlay or verification widget). "
                "Run once with --headed --setup-login to complete login manually and save the session."
            ) from exc
        print("\n[ACTION REQUIRED] Could not auto-click the login button (an overlay or verification check may be active).")
        input("Complete login manually in the browser window, then press Enter here to save session...")

    if _is_login_page(page, profile):
        if headed:
            print("\n[ACTION REQUIRED] Still on the login page.")
            input("Finish logging in inside the browser window, then press Enter here to continue...")
        if _is_login_page(page, profile):
            raise RuntimeError(
                f"Login did not complete at {page.url}. Verify credentials or complete verification in the browser."
            )

    session_file.parent.mkdir(parents=True, exist_ok=True)
    context.storage_state(path=str(session_file))


def _fill_description(page: Page, selectors: list[str], text: str) -> None:
    """Fill either a standard textarea/input or a contenteditable rich-text editor."""
    field = _find_first_visible(page, selectors, timeout_ms=8000)
    if field is None:
        raise RuntimeError(f"Description field not found on {page.url} using {selectors}")

    tag_name = field.evaluate("el => el.tagName.toLowerCase()")
    is_editable = field.evaluate("el => el.isContentEditable")

    if tag_name in {"textarea", "input"} and not is_editable:
        field.fill(text)
        return

    field.click()
    # Select existing placeholder/content and type via clipboard/input events for speed
    field.evaluate(
        """(el, value) => {
            el.focus();
            el.innerHTML = '';
            const lines = value.split('\\n');
            for (const line of lines) {
                const p = document.createElement('p');
                p.textContent = line || '\\u00a0';
                el.appendChild(p);
            }
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
        }""",
        text,
    )


def _fill_tags(page: Page, selectors: list[str], tags: list[str]) -> None:
    if not tags:
        return
    tag_input = _find_first_visible(page, selectors, timeout_ms=1500)
    if tag_input is None:
        return
    for tag in tags:
        tag_input.click()
        tag_input.fill(tag)
        tag_input.press("Enter")
        time.sleep(0.15)


def _publish_single_post(
    page: Page,
    profile: SiteProfile,
    item: PostItem,
    headed: bool,
    dry_run: bool,
) -> str:
    """Fill and submit one forum post and return its live URL."""
    if not page.url.rstrip("/").endswith("/ask"):
        page.goto(profile.ask_url, wait_until="domcontentloaded", timeout=30000)

    _handle_challenge_if_present(page, headed)

    title_input = _find_first_visible(page, profile.selectors["title"], timeout_ms=8000)
    if title_input is None:
        raise RuntimeError(f"Title input not found on {page.url}")

    title_input.fill(item.title)
    _fill_description(page, profile.selectors["description"], item.description)

    merged_tags = item.tags or profile.default_tags
    _fill_tags(page, profile.selectors["tags_input"], merged_tags)

    if dry_run:
        return f"DRY_RUN://{profile.ask_url}"

    submit_btn = _find_first_visible(page, profile.selectors["submit"], timeout_ms=5000)
    if submit_btn is None:
        raise RuntimeError(f"Submit button not found on {page.url}")

    ask_path = profile.ask_url.rstrip("/")
    submit_btn.click()
    page.wait_for_load_state("networkidle", timeout=30000)
    _handle_challenge_if_present(page, headed)

    # Wait briefly if JS redirect occurs slightly after networkidle
    deadline = time.monotonic() + 8.0
    while page.url.rstrip("/") == ask_path and time.monotonic() < deadline:
        time.sleep(0.2)

    if page.url.rstrip("/") == ask_path:
        raise RuntimeError(
            "Form submitted but URL stayed on /ask. Check required fields (e.g. tags) or site validation errors."
        )

    return page.url


class ForumPoster:
    """Manages Playwright browser lifecycle and publishes posts for a SiteProfile."""

    def __init__(
        self,
        profile: SiteProfile,
        sessions_dir: Path,
        screenshots_dir: Path,
        *,
        headed: bool = False,
    ) -> None:
        self.profile = profile
        self.session_file = sessions_dir / f"{profile.key}.json"
        self.screenshots_dir = screenshots_dir
        self.headed = headed

    def setup_login(self) -> None:
        """Open the target site, ensure login succeeds, and save session cookies."""
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=not self.headed)
            context_kwargs = (
                {"storage_state": str(self.session_file)} if self.session_file.exists() else {}
            )
            context = browser.new_context(**context_kwargs)
            page = context.new_page()
            try:
                _ensure_logged_in(page, context, self.profile, self.session_file, self.headed)
                self.session_file.parent.mkdir(parents=True, exist_ok=True)
                context.storage_state(path=str(self.session_file))
                print(f"[OK] Session saved to {self.session_file}")
            finally:
                browser.close()

    def publish_batch(
        self,
        items: list[PostItem],
        *,
        delay_seconds: float = 3.0,
        dry_run: bool = False,
        on_posted: Callable[[PostResult], None] | None = None,
    ) -> list[PostResult]:
        """Publish a list of PostItems sequentially in one authenticated browser session."""
        results: list[PostResult] = []
        if not items:
            return results

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=not self.headed)
            context_kwargs = (
                {"storage_state": str(self.session_file)} if self.session_file.exists() else {}
            )
            context = browser.new_context(**context_kwargs)
            page = context.new_page()
            try:
                _ensure_logged_in(page, context, self.profile, self.session_file, self.headed)

                for index, item in enumerate(items, start=1):
                    started = time.monotonic()
                    try:
                        live_url = _publish_single_post(
                            page, self.profile, item, headed=self.headed, dry_run=dry_run
                        )
                        status = "DRY_RUN" if dry_run else "POSTED"
                        elapsed = time.monotonic() - started
                        print(f"[{index}/{len(items)}] {status} ({elapsed:.1f}s): {item.title} -> {live_url}")
                    except Exception as exc:
                        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
                        shot = self.screenshots_dir / f"error_{self.profile.key}_{index}.png"
                        try:
                            page.screenshot(path=str(shot), full_page=True)
                        except Exception:
                            pass
                        live_url = ""
                        status = f"FAILED: {exc}"
                        print(f"[{index}/{len(items)}] FAILED: {item.title} -> {exc} (screenshot: {shot})")

                    result = PostResult(
                        site_key=self.profile.key,
                        tab_id=item.tab_id,
                        tab_name=item.tab_name,
                        title=item.title,
                        live_url=live_url,
                        status=status,
                    )
                    results.append(result)
                    if on_posted is not None and not dry_run:
                        on_posted(result)

                    if index < len(items) and delay_seconds > 0 and not dry_run:
                        time.sleep(delay_seconds)

                if not dry_run:
                    self.session_file.parent.mkdir(parents=True, exist_ok=True)
                    context.storage_state(path=str(self.session_file))
            finally:
                browser.close()

        return results
