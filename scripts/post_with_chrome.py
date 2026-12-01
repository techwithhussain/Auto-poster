"""
Post to Odoo forum using Chrome with remote debugging (CDP).

HOW IT WORKS:
  1. Opens Chrome with remote debugging on port 9222
  2. Playwright connects to the ALREADY RUNNING Chrome (with your session)
  3. No login needed — uses your existing session directly

USAGE:
  Step 1: Run this script (it launches Chrome with debugging enabled)
          python scripts\post_with_chrome.py --dry-run --limit 2

  OR manually start Chrome with debugging:
          "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222

OPTIONS:
  --dry-run      Fill form but don't click submit
  --limit N      Post only N tabs (0 = all)
  --delay SECS   Seconds between posts (default: 5)
  --headed       Show browser (default: headless for Chromium fallback)
  --tab N        Post only tab number N (1-based)
  --port N       Chrome debugging port (default: 9222)
"""

from __future__ import annotations
import argparse, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from src.google_docs_reader import load_posts_from_google_doc
from src.google_sheets_writer import SheetLogger
from src.config import PostItem, PostResult

# ─── Config ───────────────────────────────────────────────────────────────────
ASK_URL    = "https://www.odoo.com/forum/help-1/ask"
SHEET_ID   = os.getenv("GOOGLE_SHEET_ID", "1SPwnjQ2TcI4qnZl9YZSIN4XwvSs55BxF1-xHw7T3KzY")
DOC_ID     = os.getenv("GOOGLE_DOC_ID",   "13BhjMkAt3mCi-E_5ODkbEq5xfA4pgXDfSOxiTtZHBrg")
SERVICE_ACCOUNT = str(ROOT / "service_account.json")
CHROME_EXE = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
CHROME_PROFILE = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data")

# ─── Args ─────────────────────────────────────────────────────────────────────
parser = argparse.ArgumentParser()
parser.add_argument("--dry-run",  action="store_true")
parser.add_argument("--limit",    type=int,   default=0)
parser.add_argument("--delay",    type=float, default=5.0)
parser.add_argument("--headed",   action="store_true")
parser.add_argument("--tab",      type=int,   default=0)
parser.add_argument("--port",     type=int,   default=9222)
args = parser.parse_args()

CDP_URL = f"http://127.0.0.1:{args.port}"


# ─── Form helpers ─────────────────────────────────────────────────────────────
def fill_description(page, text: str):
    """Fill the Odoo contenteditable description editor."""
    selectors = [
        "div[contenteditable='true'].odoo-editor-editable",
        ".odoo-editor-editable",
        "div[contenteditable='true']",
        ".note-editable",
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
        # Try textarea fallback
        ta = page.locator("textarea[name='content']").first
        if ta.is_visible():
            ta.fill(text)
            return
        raise RuntimeError("Description editor not found")

    editor.click()
    editor.evaluate("""(el, value) => {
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
    }""", text)


def post_one(page, item: PostItem, dry_run: bool) -> str:
    """Fill and submit one forum post, return live URL."""
    page.goto(ASK_URL, wait_until="domcontentloaded", timeout=30000)
    time.sleep(1)

    # Check logged in
    if "/login" in page.url or "/web/login" in page.url:
        raise RuntimeError("Not logged in — open odoo.com in Chrome and log in first")

    # Fill Title
    title_sel = "input[name='post_name'], input#post_name, input[placeholder*='itle' i]"
    page.wait_for_selector(title_sel, timeout=10000)
    title_input = page.locator(title_sel).first
    title_input.click()
    title_input.fill(item.title)

    # Fill Description
    page.wait_for_load_state("domcontentloaded")
    time.sleep(0.5)
    fill_description(page, item.description)

    # Fill Tags (required field - add "odoo" as default tag)
    try:
        tag_input = page.locator("input.o_input[id*='tag'], .o_field_many2many_tags input, input[placeholder*='Tag' i]").first
        if tag_input.is_visible():
            tag_input.click()
            tag_input.fill("odoo")
            time.sleep(0.5)
            # Select first suggestion from dropdown
            dropdown_item = page.locator(".o_tag_badge_text, .o_dropdown_item, li.ui-menu-item").first
            if dropdown_item.is_visible():
                dropdown_item.click()
            else:
                tag_input.press("Enter")
            time.sleep(0.3)
    except Exception:
        pass  # Tags optional

    if dry_run:
        print(f"  [DRY-RUN] ✓ Form filled: {item.title[:60]}")
        return f"DRY_RUN://{ASK_URL}"

    # Submit
    submit_btns = [
        "button:has-text('Post Your Question')",
        "button[type='submit'].btn-primary",
        "button.btn-primary:visible",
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

    # Click submit and wait for navigation
    ask_url_base = ASK_URL.rstrip("/")
    with page.expect_navigation(timeout=30000, wait_until="domcontentloaded"):
        submit.click()

    # Extra wait if still on ask page
    if "/ask" in page.url:
        time.sleep(3)
        if "/ask" in page.url:
            # Try JS submit as fallback
            page.evaluate("document.querySelector('form').submit()")
            time.sleep(5)

    # Wait for redirect away from /ask
    deadline = time.monotonic() + 12.0
    while "/ask" in page.url and time.monotonic() < deadline:
        time.sleep(0.3)

    if "/ask" in page.url:
        # Try to get error
        try:
            err = page.locator(".alert-danger, .o_notification_error").first.inner_text(timeout=2000)
            raise RuntimeError(f"Form error: {err}")
        except Exception:
            raise RuntimeError("Stayed on /ask — check Tags field or form validation")

    return page.url


# ─── Launch Chrome with debugging ─────────────────────────────────────────────
def launch_chrome_with_debug(port: int) -> subprocess.Popen | None:
    """Try to launch Chrome with remote debugging. Returns process if started."""
    import urllib.request
    # First check if already running on this port
    try:
        urllib.request.urlopen(f"http://localhost:{port}/json/version", timeout=2)
        print(f"    ✓ Chrome already running with debugging on port {port}")
        return None
    except Exception:
        pass

    # Launch Chrome with existing profile + debugging
    cmd = [
        CHROME_EXE,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={CHROME_PROFILE}",
        "--no-first-run",
        "--no-default-browser-check",
        "https://www.odoo.com/my/home",
    ]
    print(f"    Launching Chrome with debugging on port {port} ...")
    try:
        proc = subprocess.Popen(cmd)
        time.sleep(3)  # Wait for Chrome to start
        return proc
    except FileNotFoundError:
        print(f"    [!] Chrome not found at: {CHROME_EXE}")
        return None


# ─── Main ─────────────────────────────────────────────────────────────────────
def main():
    print("=== Odoo Forum Poster (Chrome CDP Mode) ===\n")

    # Read posts
    print("[1/4] Reading Google Doc tabs ...")
    items = load_posts_from_google_doc(
        doc_url_or_id=DOC_ID,
        service_account_file=Path(SERVICE_ACCOUNT),
    )
    print(f"      Found {len(items)} tabs")

    if args.tab:
        items = [i for i in items if items.index(i) + 1 == args.tab]
        print(f"      Filtered to tab {args.tab}")

    if args.limit:
        items = items[:args.limit]
        print(f"      Limited to {args.limit}")

    # Connect to Sheet
    print("[2/4] Connecting to Google Sheet ...")
    logger = SheetLogger(
        sheet_url_or_id=SHEET_ID,
        service_account_file=Path(SERVICE_ACCOUNT),
    )
    _, posted_titles = logger.load_posted_keys()
    pending = [i for i in items if i.title.lower() not in posted_titles]
    print(f"      {len(posted_titles)} already posted, {len(pending)} pending")

    if not pending:
        print("All posts done! Nothing to do.")
        return

    # Launch/connect Chrome
    print(f"[3/4] Connecting to Chrome (port {args.port}) ...")
    chrome_proc = launch_chrome_with_debug(args.port)

    print(f"      Mode: {'DRY-RUN' if args.dry_run else 'LIVE'} | Posts: {len(pending)} | Delay: {args.delay}s\n")

    from playwright.sync_api import sync_playwright

    results: list[PostResult] = []

    with sync_playwright() as p:
        # Try CDP connect first (Chrome with debugging)
        context = None
        try:
            browser = p.chromium.connect_over_cdp(CDP_URL, timeout=5000)
            # Use existing context (your logged-in session)
            if browser.contexts:
                context = browser.contexts[0]
                page = context.new_page()
            else:
                context = browser.new_context()
                page = context.new_page()
            print(f"      ✓ Connected to Chrome via CDP!\n")
        except Exception as e:
            print(f"      CDP connect failed: {e}")
            print("      Falling back to Playwright Chromium with saved session ...")
            session_file = ROOT / "sessions" / "odoo_help.json"
            if session_file.exists():
                browser2 = p.chromium.launch(headless=not args.headed)
                context = browser2.new_context(storage_state=str(session_file))
                page = context.new_page()
            else:
                print(f"\n[ERROR] No session at {session_file} and CDP unavailable.")
                print("Please run Chrome with debugging:")
                print(f'  "{CHROME_EXE}" --remote-debugging-port={args.port} --user-data-dir="{CHROME_PROFILE}"')
                if chrome_proc:
                    chrome_proc.terminate()
                sys.exit(1)

        # Verify login
        print("      Checking login status ...")
        page.goto("https://www.odoo.com/my/home", wait_until="domcontentloaded", timeout=20000)
        if "/login" in page.url:
            print("[!] Not logged in. Open Chrome, go to odoo.com and log in first.")
            if chrome_proc:
                chrome_proc.terminate()
            sys.exit(1)
        print("      ✓ Logged in!\n")

        for idx, item in enumerate(pending, start=1):
            print(f"[{idx}/{len(pending)}] {item.title[:70]}")
            started = time.monotonic()
            try:
                live_url = post_one(page, item, dry_run=args.dry_run)
                elapsed  = time.monotonic() - started
                status   = "DRY_RUN" if args.dry_run else "POSTED"
                print(f"           ✓ {status} in {elapsed:.1f}s → {live_url}")
            except Exception as exc:
                elapsed  = time.monotonic() - started
                live_url = ""
                status   = f"FAILED: {exc}"
                print(f"           ✗ FAILED ({elapsed:.1f}s): {exc}")
                shot_dir = ROOT / "screenshots"
                shot_dir.mkdir(exist_ok=True)
                try:
                    page.screenshot(path=str(shot_dir / f"error_{idx}.png"), full_page=True)
                    print(f"             Screenshot: {shot_dir}/error_{idx}.png")
                except Exception:
                    pass

            result = PostResult(
                site_key="odoo_help", tab_id=item.tab_id, tab_name=item.tab_name,
                title=item.title, live_url=live_url, status=status,
            )
            results.append(result)

            if not args.dry_run and live_url:
                try:
                    logger.append_result(result)
                    print(f"           ✓ URL saved to Sheet")
                except Exception as e:
                    print(f"           [!] Sheet save failed: {e}")

            if idx < len(pending) and args.delay > 0 and not args.dry_run:
                print(f"           ⏳ Waiting {args.delay}s ...")
                time.sleep(args.delay)

    if chrome_proc:
        chrome_proc.terminate()

    # Summary
    ok  = sum(1 for r in results if "FAIL" not in r.status)
    err = sum(1 for r in results if "FAIL" in r.status)
    print(f"\n[4/4] Done! ✓ {ok} posted, ✗ {err} failed")
    if args.dry_run:
        print("      *** DRY-RUN — nothing actually posted. Remove --dry-run to go live. ***")


if __name__ == "__main__":
    main()
