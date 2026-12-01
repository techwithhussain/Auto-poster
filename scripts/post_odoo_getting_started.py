"""
Odoo Forum (Getting Started) poster via Chrome CDP.

TARGET:
  https://www.odoo.com/forum/getting-started-3/ask

HOW IT WORKS:
  1. Reads content from Google Docs tabs
  2. Connects to Chrome via CDP (port 9222)
  3. Logs in to Odoo if needed (using configured email/password)
  4. Fills Title, Description, Tags and clicks Post Your Question
  5. Saves the live URL to Google Sheet immediately

USAGE:
  .venv\\Scripts\\python.exe scripts\\post_odoo_getting_started.py --dry-run --limit 1
  .venv\\Scripts\\python.exe scripts\\post_odoo_getting_started.py --tab 1
  .venv\\Scripts\\python.exe scripts\\post_odoo_getting_started.py --delay 15
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from src.config import PostItem, PostResult
from src.google_docs_reader import load_posts_from_google_doc
from src.google_sheets_writer import SheetLogger

# ─── Config ───────────────────────────────────────────────────────────────────
SITE_KEY = "odoo_getting_started"
ASK_URL = "https://www.odoo.com/forum/getting-started-3/ask"
LOGIN_URL = "https://www.odoo.com/web/login"

ODOO_EMAIL = os.getenv("ODOO_GS_EMAIL", "lojem58482@drtall.com")
ODOO_PASSWORD = os.getenv("ODOO_GS_PASSWORD", "qwerty7@@")

SHEET_ID = os.getenv("GOOGLE_SHEET_ID", "1SPwnjQ2TcI4qnZl9YZSIN4XwvSs55BxF1-xHw7T3KzY")
DOC_ID = os.getenv("GOOGLE_DOC_ID", "13BhjMkAt3mCi-E_5ODkbEq5xfA4pgXDfSOxiTtZHBrg")
SERVICE_ACCOUNT = str(ROOT / "service_account.json")

# ─── Args ─────────────────────────────────────────────────────────────────────
parser = argparse.ArgumentParser(description="Post to Odoo Getting Started Forum")
parser.add_argument("--dry-run", action="store_true", help="Fill form without submitting")
parser.add_argument("--limit", type=int, default=0, help="Only post N tabs (0 = all)")
parser.add_argument("--delay", type=float, default=15.0, help="Seconds between posts (default: 15)")
parser.add_argument("--tab", type=int, default=0, help="Post only tab number N (1-based)")
parser.add_argument("--port", type=int, default=9222, help="Chrome debugging port (default: 9222)")
args = parser.parse_args()

CDP_URL = f"http://127.0.0.1:{args.port}"


# ─── Helpers ──────────────────────────────────────────────────────────────────
def ensure_logged_in(page) -> None:
    """Verify Odoo login; auto-fill credentials if on login page."""
    page.goto("https://www.odoo.com/my/home", wait_until="domcontentloaded", timeout=25000)
    time.sleep(2)

    if "/login" not in page.url and "/web/login" not in page.url:
        print("      ✓ Logged in to Odoo!")
        return

    print(f"      Not logged in — logging in as {ODOO_EMAIL} ...")
    try:
        email_input = page.locator("input[name='login'], input#login").first
        pass_input = page.locator("input[name='password'], input#password").first
        email_input.wait_for(state="visible", timeout=10000)
        email_input.fill(ODOO_EMAIL)
        pass_input.fill(ODOO_PASSWORD)

        submit_btn = page.locator(
            "form.oe_login_form button[type='submit'], button[type='submit']:has-text('Log in'), button[type='submit']"
        ).first
        submit_btn.click()
        time.sleep(4)
    except Exception as e:
        print(f"      [!] Auto-login fill issue: {e}")

    # Wait if CAPTCHA / verification is shown
    if "/login" in page.url or "/web/login" in page.url:
        print("      ⚠️  Login not complete yet (CAPTCHA or verification ho sakta hai).")
        print("      Chrome mein login complete karo — 45 seconds wait kar raha hoon ...")
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            time.sleep(2)
            if "/login" not in page.url and "/web/login" not in page.url:
                break

    if "/login" in page.url or "/web/login" in page.url:
        raise RuntimeError("Odoo login failed — please log in manually in Chrome first")

    print("      ✓ Logged in to Odoo!")


def fill_description(page, text: str) -> None:
    """Fill the Odoo contenteditable description editor."""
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


def post_one(page, item: PostItem, dry_run: bool) -> str:
    """Fill and submit one Odoo forum post, return live URL."""
    page.goto(ASK_URL, wait_until="domcontentloaded", timeout=30000)
    time.sleep(2)

    if "/login" in page.url or "/web/login" in page.url:
        ensure_logged_in(page)
        page.goto(ASK_URL, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

    # Fill Title
    title_sel = "input[name='post_name'], input#post_name, input[placeholder*='itle' i]"
    page.wait_for_selector(title_sel, timeout=15000)
    title_input = page.locator(title_sel).first
    title_input.click()
    title_input.fill(item.title)
    time.sleep(0.3)

    # Fill Description
    fill_description(page, item.description)
    time.sleep(0.5)
    print(f"  Filled title + {len(item.description):,} chars description")

    # Fill Tags (try if tag input exists and is visible)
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
        print(f"  [DRY-RUN] ✓ Form filled: {item.title[:55]}")
        return f"DRY_RUN://{ASK_URL}"

    # Find and click Submit button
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
    print("  Clicked Submit — waiting for live URL ...")

    # Wait for redirect away from /ask
    deadline = time.monotonic() + 25.0
    while "/ask" in page.url and time.monotonic() < deadline:
        time.sleep(0.5)

    if "/ask" in page.url:
        # Check for visible error message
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


# ─── Main ─────────────────────────────────────────────────────────────────────
def main() -> None:
    print("=== Odoo Forum Poster (Getting Started) ===\n")

    # 1. Read Google Doc
    print("[1/4] Reading Google Doc tabs ...")
    items = load_posts_from_google_doc(
        doc_url_or_id=DOC_ID,
        service_account_file=Path(SERVICE_ACCOUNT),
    )
    print(f"      Found {len(items)} tabs")

    if args.tab:
        items = [items[args.tab - 1]] if args.tab <= len(items) else []
        print(f"      Filtered to tab {args.tab}")

    if args.limit:
        items = items[: args.limit]
        print(f"      Limited to {args.limit}")

    if not items:
        print("No items to post.")
        return

    # 2. Connect to Google Sheet
    print("[2/4] Connecting to Google Sheet ...")
    logger = SheetLogger(
        sheet_url_or_id=SHEET_ID,
        service_account_file=Path(SERVICE_ACCOUNT),
    )
    posted_tab_ids, posted_titles = logger.load_posted_keys(site_key=SITE_KEY)
    pending = [
        i
        for i in items
        if (i.tab_id not in posted_tab_ids if i.tab_id else i.title.lower() not in posted_titles)
    ]
    print(f"      {len(posted_tab_ids)} already done on {SITE_KEY}, {len(pending)} pending")

    if not pending:
        print("All done! Nothing to post.")
        return

    # 3. Connect to Chrome via CDP
    print(f"[3/4] Connecting to Chrome (port {args.port}) ...")
    from playwright.sync_api import sync_playwright

    results: list[PostResult] = []

    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp(CDP_URL, timeout=5000)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            print("      ✓ Connected to Chrome via CDP!\n")
        except Exception as e:
            print(f"      ✗ CDP connect failed: {e}")
            print("      Pehle Chrome ko debug mode mein kholo (1_Start_Chrome.bat ya START_ODOO.bat)")
            sys.exit(1)

        ensure_logged_in(page)
        print(f"\n      Mode: {'DRY-RUN' if args.dry_run else 'LIVE'} | Posts: {len(pending)} | Delay: {args.delay}s\n")

        for idx, item in enumerate(pending, start=1):
            print(f"[{idx}/{len(pending)}] {item.title[:70]}")
            started = time.monotonic()
            try:
                live_url = post_one(page, item, dry_run=args.dry_run)
                elapsed = time.monotonic() - started
                status = "DRY_RUN" if args.dry_run else "POSTED"
                print(f"           ✓ {status} in {elapsed:.1f}s -> {live_url}")
            except Exception as exc:
                elapsed = time.monotonic() - started
                live_url = ""
                status = f"FAILED: {exc}"
                print(f"           ✗ FAILED ({elapsed:.1f}s): {exc}")
                shot_dir = ROOT / "screenshots"
                shot_dir.mkdir(exist_ok=True)
                try:
                    page.screenshot(path=str(shot_dir / f"odoo_gs_error_{idx}.png"), full_page=True)
                except Exception:
                    pass

            result = PostResult(
                site_key=SITE_KEY,
                tab_id=item.tab_id,
                tab_name=item.tab_name,
                title=item.title,
                live_url=live_url,
                status=status,
            )
            results.append(result)

            if not args.dry_run and live_url:
                try:
                    logger.append_result(result)
                    print("           ✓ URL saved to Sheet")
                except Exception as e:
                    print(f"           [!] Sheet save failed: {e}")

            if idx < len(pending) and args.delay > 0 and not args.dry_run:
                print(f"           ⏳ Waiting {args.delay}s ...")
                time.sleep(args.delay)

    ok = sum(1 for r in results if "FAIL" not in r.status)
    err = sum(1 for r in results if "FAIL" in r.status)
    print(f"\n[4/4] Done! ✓ {ok} posted, ✗ {err} failed")
    if args.dry_run:
        print("      *** DRY-RUN — nothing actually posted. Remove --dry-run to go live. ***")


if __name__ == "__main__":
    main()

