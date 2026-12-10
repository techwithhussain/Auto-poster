"""Quizlet Study Guides plugin (https://quizlet.com/study-guides/upload)."""

from __future__ import annotations

import time
from typing import Callable

from src.config import PostItem
from src.notifier import play_alert_sound
from src.site_plugins import SiteInfo


class QuizletPlugin:
    """Posts Google Doc tabs to Quizlet Study Guides with exact content replacement."""

    info = SiteInfo(
        key="quizlet",
        display_name="Quizlet (Study Guides)",
        login_url="https://quizlet.com/login",
        chrome_profile_dir=r"C:\ChromeDebug",
        default_delay=10.0,
        notes="Log in to Quizlet in the launched Chrome window; solve Press & Hold if prompted.",
    )

    UPLOAD_URL = "https://quizlet.com/study-guides/upload"

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        page.goto("https://quizlet.com/latest", wait_until="domcontentloaded", timeout=20000)
        time.sleep(1.5)
        if "login" in page.url.lower() or "sign-in" in page.url.lower():
            play_alert_sound()
            log("⚠️  Not logged in to Quizlet — please log in inside Chrome (waiting 45s) ...")
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                time.sleep(2)
                if "login" not in page.url.lower() and "sign-in" not in page.url.lower():
                    break
        if "login" in page.url.lower() or "sign-in" in page.url.lower():
            raise RuntimeError("Not logged in to Quizlet — please log in inside Chrome first")
        log("✓ Logged in to Quizlet!")

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        page.goto(self.UPLOAD_URL, wait_until="domcontentloaded", timeout=30000)
        time.sleep(3)

        if "login" in page.url.lower() or "sign-in" in page.url.lower():
            raise RuntimeError("Not logged in — log in to Quizlet in Chrome first")

        page_text = page.inner_text("body")
        low_body = page_text.lower()
        if any(tok in low_body for tok in ("study guide limit", "reached your limit", "upgrade to quizlet plus", "monthly limit", "daily limit")):
            raise RuntimeError("Quizlet limit reached on this account")
        if "press & hold" in low_body or "confirm you are human" in low_body:
            play_alert_sound()
            log("  ⚠️  BOT CHALLENGE detected! Go to Chrome and Press & Hold (waiting 30s) ...")
            time.sleep(30)
            page.reload(wait_until="domcontentloaded")
            time.sleep(3)

        try:
            page.wait_for_selector("textarea", timeout=20000)
        except Exception:
            body_now = page.inner_text("body").lower()
            if "press & hold" in body_now or "confirm you are human" in body_now:
                play_alert_sound()
                log("  ⚠️  BOT CHALLENGE detected! Go to Chrome and Press & Hold (waiting 30s) ...")
                time.sleep(30)
                page.reload(wait_until="domcontentloaded")
                time.sleep(3)
                page.wait_for_selector("textarea", timeout=20000)
            else:
                raise
        notes_text = f"{item.title}\n\n{item.description}"

        textarea = page.locator("textarea").first
        textarea.click()
        textarea.fill("")
        textarea.fill(notes_text)
        time.sleep(0.5)
        log(f"  Filled {len(notes_text):,} characters")

        if dry_run:
            log(f"  [DRY-RUN] ✓ Would generate study guide for: {item.title[:50]}")
            return f"DRY_RUN://{self.UPLOAD_URL}"

        generate_btn = page.locator("button[name='Generate'], button:has-text('Generate')").first
        if not generate_btn.is_visible():
            raise RuntimeError("Generate button not found or not visible")

        study_guide_url = None
        for attempt in range(1, 4):
            if attempt > 1:
                log(f"  🔄 Retry attempt {attempt}/3 ...")
                page.goto(self.UPLOAD_URL, wait_until="domcontentloaded", timeout=30000)
                time.sleep(3)
                try:
                    page.wait_for_selector("textarea", timeout=20000)
                except Exception:
                    body_now = page.inner_text("body").lower()
                    if "press & hold" in body_now or "confirm you are human" in body_now:
                        play_alert_sound()
                        log("  ⚠️  BOT CHALLENGE detected! Go to Chrome and Press & Hold (waiting 30s) ...")
                        time.sleep(30)
                        page.reload(wait_until="domcontentloaded")
                        time.sleep(3)
                        page.wait_for_selector("textarea", timeout=20000)
                    else:
                        raise
                textarea = page.locator("textarea").first
                textarea.click()
                textarea.fill("")
                textarea.fill(notes_text)
                time.sleep(0.5)
                generate_btn = page.locator("button[name='Generate'], button:has-text('Generate')").first

            generate_btn.click()
            log("  Clicked Generate — waiting for study guide ...")

            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                time.sleep(2)
                current_url = page.url
                if "/upgrade" in current_url.lower() or "/plus" in current_url.lower():
                    raise RuntimeError("Quizlet limit reached — redirected to upgrade")
                if "study-guide" in current_url and "upload" not in current_url:
                    study_guide_url = current_url
                    break
                try:
                    body_text = page.inner_text("body")
                    low_b = body_text.lower()
                    if any(tok in low_b for tok in ("study guide limit", "reached your limit", "upgrade to quizlet plus", "daily limit")):
                        raise RuntimeError("Quizlet limit reached on this account")
                    if "there was an error" in low_b or "please try again" in low_b:
                        log(f"  ⚠️  Quizlet error on attempt {attempt} — retrying ...")
                        break
                except RuntimeError:
                    raise
                except Exception:
                    pass

            if study_guide_url:
                break
            if attempt == 3:
                raise RuntimeError("Quizlet Generate failed 3 times")

        time.sleep(2)
        log(f"  Study guide created: {study_guide_url}")
        log("  Opening Edit mode to paste exact original content ...")

        page.goto(study_guide_url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(3)

        # Update the top Study Guide H1 title via "... -> Edit title" (Quizlet limits title to 60 chars)
        try:
            more_btn = page.get_by_role("button", name="more horizontal").last
            if more_btn.is_visible():
                more_btn.click()
                time.sleep(0.7)
                edit_title_item = page.get_by_text("Edit title", exact=True).first
                if edit_title_item.is_visible():
                    edit_title_item.click()
                    time.sleep(0.7)
                    title_ta = page.locator("textarea").first
                    title_ta.wait_for(state="visible", timeout=5000)
                    max_len = int(title_ta.get_attribute("maxlength") or "60")
                    clean_title = item.title.strip()[:max_len]
                    title_ta.fill(clean_title)
                    title_ta.press("Enter")
                    time.sleep(1.5)
                    log(f"  ✓ Updated H1 Title ({len(clean_title)}/{max_len} chars): {clean_title}")
        except Exception as exc:
            log(f"  [!] H1 Title edit skipped: {exc}")

        page.evaluate("window.scrollTo(0, 400)")
        time.sleep(1)

        clicked = page.evaluate("""() => {
            const buttons = Array.from(document.querySelectorAll("button"));
            const editBtn = buttons.find(b => b.textContent.trim() === "Edit");
            if (editBtn) { editBtn.click(); return true; }
            return false;
        }""")
        if not clicked:
            try:
                page.locator("button:has-text('Edit')").last.click(force=True)
                clicked = True
            except Exception:
                pass

        if not clicked:
            log("  [!] Edit button not clickable — returning view URL")
            return study_guide_url

        time.sleep(3)
        page.wait_for_selector("[contenteditable='true']", timeout=15000)
        time.sleep(1.2)

        for _att in range(3):
            try:
                editor = page.locator("[contenteditable='true']").first
                editor.scroll_into_view_if_needed(timeout=5000)
                editor.click(timeout=5000)
                break
            except Exception:
                time.sleep(1.0)
        else:
            editor = page.locator("[contenteditable='true']").first
            editor.click(force=True)
        time.sleep(0.5)

        # Use real Ctrl+A + Backspace so ProseMirror/TipTap deletes 100% of AI content
        for _ in range(3):
            page.keyboard.press("Control+a")
            time.sleep(0.2)
            page.keyboard.press("Backspace")
            time.sleep(0.3)
            remaining = editor.inner_text().strip()
            if not remaining:
                break

        # Fallback if editor still has leftover nodes
        if editor.inner_text().strip():
            editor.evaluate("""(el) => {
                el.focus();
                el.innerHTML = '<p><br></p>';
                el.dispatchEvent(new Event('input', { bubbles: true }));
            }""")
            time.sleep(0.3)
            editor.click()

        exact_content = f"{item.title}\n\n{item.description}"
        paragraphs = [p.strip() for p in exact_content.split("\n\n") if p.strip()]
        if not paragraphs:
            paragraphs = [exact_content]

        for p_idx, para in enumerate(paragraphs):
            if p_idx > 0:
                page.keyboard.press("Enter")
                page.keyboard.press("Enter")
            editor.evaluate(
                """(el, chunk) => {
                el.focus();
                document.execCommand('insertText', false, chunk);
            }""",
                para,
            )
        time.sleep(1.5)
        log(f"  ✓ Exact content pasted ({len(exact_content):,} chars)")

        try:
            done_btn = page.locator("button:has-text('Done')").first
            if done_btn.is_visible():
                done_btn.click()
                time.sleep(3)
                log("  ✓ Saved!")
            else:
                page.evaluate("""() => {
                    const btns = Array.from(document.querySelectorAll("button"));
                    const done = btns.find(b => b.textContent.trim() === "Done");
                    if (done) done.click();
                }""")
                time.sleep(3)
        except Exception as exc:
            log(f"  [!] Done button issue: {exc}")

        try:
            body_after = page.inner_text("body").lower()
            if "all content here has been removed" in body_after:
                raise RuntimeError("Quizlet editor cleared content after save — please retry")
        except RuntimeError:
            raise
        except Exception:
            pass

        return study_guide_url

