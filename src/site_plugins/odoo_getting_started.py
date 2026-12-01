"""Odoo Getting Started Forum plugin (https://www.odoo.com/forum/getting-started-3/ask)."""

from __future__ import annotations

import os
import time
from typing import Callable

from src.config import PostItem
from src.site_plugins import SiteInfo


class OdooGettingStartedPlugin:
    """Posts Google Doc tabs to Odoo Getting Started Forum via Chrome CDP."""

    info = SiteInfo(
        key="odoo_getting_started",
        display_name="Odoo Forum (Getting Started)",
        login_url="https://www.odoo.com/web/login",
        chrome_profile_dir=r"C:\ChromeDebugOdoo",
        default_delay=15.0,
        notes="Log in to Odoo in the launched Chrome window before posting.",
    )

    ASK_URL = "https://www.odoo.com/forum/getting-started-3/ask"

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify Odoo login; auto-fill env credentials if configured and on login page."""
        page.goto("https://www.odoo.com/my/home", wait_until="domcontentloaded", timeout=25000)
        time.sleep(2)

        if "/login" not in page.url and "/web/login" not in page.url:
            log("✓ Logged in to Odoo!")
            return

        email = os.getenv("ODOO_GS_EMAIL", "").strip()
        password = os.getenv("ODOO_GS_PASSWORD", "").strip()
        if email and password:
            log("Not logged in — attempting auto-login with configured account ...")
            try:
                email_input = page.locator("input[name='login'], input#login").first
                pass_input = page.locator("input[name='password'], input#password").first
                email_input.wait_for(state="visible", timeout=10000)
                email_input.fill(email)
                pass_input.fill(password)
                submit_btn = page.locator(
                    "form.oe_login_form button[type='submit'], button[type='submit']:has-text('Log in'), button[type='submit']"
                ).first
                submit_btn.click()
                time.sleep(4)
            except Exception as exc:
                log(f"[!] Auto-login fill issue: {exc}")

        if "/login" in page.url or "/web/login" in page.url:
            log("⚠️  Please complete Odoo login in Chrome (waiting up to 45s) ...")
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                time.sleep(2)
                if "/login" not in page.url and "/web/login" not in page.url:
                    break

        if "/login" in page.url or "/web/login" in page.url:
            raise RuntimeError("Odoo login failed — please log in manually in Chrome first")

        log("✓ Logged in to Odoo!")

    @staticmethod
    def _fill_description(page, text: str) -> None:
        selectors = [
            "div[contenteditable='true'].odoo-editor-editable",
            ".odoo-editor-editable",
            ".note-editable",
            "div[contenteditable='true']",
        ]
        editor = None
        for sel in selectors:
            try:
                loc = page.locator(sel).first
                if loc.is_visible():
                    editor = loc
                    break
            except Exception:
                continue

        if editor is None:
            ta = page.locator("textarea[name='content'], textarea[name='description']").first
            if ta.is_visible():
                ta.fill(text)
                return
            raise RuntimeError("Description editor not found")

        editor.click()
        time.sleep(0.3)
        editor.evaluate(
            """(el, value) => {
            el.focus();
            el.innerHTML = '';
            const lines = value.split('\\n').filter(l => l.trim());
            if (lines.length === 0) lines.push(value);
            for (const line of lines) {
                const p = document.createElement('p');
                p.textContent = line;
                el.appendChild(p);
            }
            el.dispatchEvent(new Event('input',  { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
        }""",
            text,
        )

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        page.goto(self.ASK_URL, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

        if "/login" in page.url or "/web/login" in page.url:
            self.ensure_logged_in(page, log)
            page.goto(self.ASK_URL, wait_until="domcontentloaded", timeout=30000)
            time.sleep(2)

        title_sel = "input[name='post_name'], input#post_name, input[placeholder*='itle' i]"
        page.wait_for_selector(title_sel, timeout=15000)
        title_input = page.locator(title_sel).first
        title_input.click()
        title_input.fill(item.title)
        time.sleep(0.3)

        self._fill_description(page, item.description)
        time.sleep(0.5)
        log(f"  Filled title + {len(item.description):,} chars description")

        try:
            tag_input = page.locator(
                "input.select2-input, input.o_input[id*='tag'], .o_field_many2many_tags input, input[placeholder*='Tag' i]"
            ).first
            if tag_input.is_visible():
                tag_input.click()
                tag_input.fill("odoo")
                time.sleep(0.6)
                dropdown_item = page.locator(
                    ".select2-results li, .o_tag_badge_text, .o_dropdown_item, li.ui-menu-item"
                ).first
                if dropdown_item.is_visible():
                    dropdown_item.click()
                else:
                    tag_input.press("Enter")
                time.sleep(0.3)
        except Exception:
            pass

        if dry_run:
            log(f"  [DRY-RUN] ✓ Form filled: {item.title[:55]}")
            return f"DRY_RUN://{self.ASK_URL}"

        submit_btns = [
            "button:has-text('Post Your Question')",
            "form[action*='/ask'] button[type='submit']",
            "button.o_wforum_submit_post",
            "button[type='submit'].btn-primary",
        ]
        submit = None
        for sel in submit_btns:
            try:
                loc = page.locator(sel).first
                if loc.is_visible():
                    submit = loc
                    break
            except Exception:
                continue

        if submit is None:
            raise RuntimeError("Submit button not found")

        submit.click()
        log("  Clicked Submit — waiting for live URL ...")

        deadline = time.monotonic() + 25.0
        while "/ask" in page.url and time.monotonic() < deadline:
            time.sleep(0.5)

        if "/ask" in page.url:
            for err_sel in (".alert-danger", ".o_notification_error", ".text-danger"):
                try:
                    err_loc = page.locator(err_sel).first
                    if err_loc.is_visible():
                        err_text = err_loc.inner_text(timeout=2000).strip()
                        if err_text:
                            raise RuntimeError(f"Odoo form error: {err_text}")
                except RuntimeError:
                    raise
                except Exception:
                    pass
            raise RuntimeError("Stayed on /ask — check Tags, XP/karma, or captcha in Chrome")

        return page.url

