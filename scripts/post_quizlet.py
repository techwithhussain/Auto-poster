"""
Quizlet Study Guide poster via Chrome CDP.

HOW IT WORKS:
  1. Reads content from Google Docs tabs
  2. Connects to your Chrome (already logged in to Quizlet)
  3. Pastes content → clicks Generate → waits for study guide
  4. Saves the live URL to Google Sheet

USAGE:
  python scripts\post_quizlet.py --dry-run --limit 2
  python scripts\post_quizlet.py --limit 5 --delay 10
  python scripts\post_quizlet.py          # all tabs

OPTIONS:
  --dry-run   Fill form but don't click Generate
  --limit N   Only post N tabs (0 = all)
  --delay N   Seconds between posts (default: 10)
  --tab N     Post only tab number N (1-based)
  --port N    Chrome debugging port (default: 9222)
"""

from __future__ import annotations
import argparse, os, sys, time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from src.google_docs_reader import load_posts_from_google_doc
from src.google_sheets_writer import SheetLogger
from src.config import PostItem, PostResult

# ─── Config ───────────────────────────────────────────────────────────────────
UPLOAD_URL   = "https://quizlet.com/study-guides/upload"
SHEET_ID     = os.getenv("GOOGLE_SHEET_ID", "1SPwnjQ2TcI4qnZl9YZSIN4XwvSs55BxF1-xHw7T3KzY")
DOC_ID       = os.getenv("GOOGLE_DOC_ID",   "13BhjMkAt3mCi-E_5ODkbEq5xfA4pgXDfSOxiTtZHBrg")
SERVICE_ACCOUNT = str(ROOT / "service_account.json")

# ─── Args ─────────────────────────────────────────────────────────────────────
parser = argparse.ArgumentParser(description="Post to Quizlet Study Guides")
parser.add_argument("--dry-run", action="store_true")
parser.add_argument("--limit",   type=int,   default=0)
parser.add_argument("--delay",   type=float, default=10.0)
parser.add_argument("--tab",     type=int,   default=0)
parser.add_argument("--port",    type=int,   default=9222)
args = parser.parse_args()

CDP_URL = f"http://127.0.0.1:{args.port}"


# ─── Post one study guide ─────────────────────────────────────────────────────
def post_one(page, item: PostItem, dry_run: bool) -> str:
    """Fill Quizlet form and generate study guide, return live URL."""

    # Navigate to upload page (fresh each time)
    page.goto(UPLOAD_URL, wait_until="domcontentloaded", timeout=30000)
    time.sleep(3)  # Wait for React SPA to load

    # Check still logged in
    if "login" in page.url.lower() or "sign-in" in page.url.lower():
        raise RuntimeError("Not logged in — log in to Quizlet in Chrome first")

    # Check for bot challenge ("Press & Hold")
    page_text = page.inner_text("body")
    if "press & hold" in page_text.lower() or "confirm you are human" in page_text.lower():
        print("  ⚠️  BOT CHALLENGE detected! Go to Chrome and Press & Hold the button.")
        print("  Waiting 30 seconds for you to complete it ...")
        time.sleep(30)
        page.reload(wait_until="domcontentloaded")
        time.sleep(3)

    # Wait for textarea (Quizlet SPA may take time)
    page.wait_for_selector("textarea", timeout=20000)

    # Combine title + content as the notes text (for AI to create the guide)
    notes_text = f"{item.title}\n\n{item.description}"

    # Fill textarea with just enough to create the guide
    textarea = page.locator("textarea").first
    textarea.click()
    textarea.fill("")
    textarea.fill(notes_text)
    time.sleep(0.5)

    char_count = len(notes_text)
    print(f"  Filled {char_count:,} characters")

    if dry_run:
        print(f"  [DRY-RUN] ✓ Would generate study guide for: {item.title[:50]}")
        return f"DRY_RUN://{UPLOAD_URL}"

    # Click Generate button
    generate_btn = page.locator("button[name='Generate'], button:has-text('Generate')").first
    if not generate_btn.is_visible():
        raise RuntimeError("Generate button not found or not visible")

    # Try Generate up to 3 times (Quizlet sometimes errors on first try)
    study_guide_url = None
    for attempt in range(1, 4):
        if attempt > 1:
            print(f"  🔄 Retry attempt {attempt}/3 ...")
            page.goto(UPLOAD_URL, wait_until="domcontentloaded", timeout=30000)
            time.sleep(3)
            page.wait_for_selector("textarea", timeout=20000)
            textarea = page.locator("textarea").first
            textarea.click()
            textarea.fill("")
            textarea.fill(notes_text)
            time.sleep(0.5)
            generate_btn = page.locator("button[name='Generate'], button:has-text('Generate')").first

        generate_btn.click()
        print(f"  Clicked Generate — waiting for study guide ...")

        # Wait up to 60s — checking for error every 2s
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            time.sleep(2)
            current_url = page.url
            if "study-guide" in current_url and "upload" not in current_url:
                study_guide_url = current_url
                break
            # Check for Quizlet error message
            try:
                body_text = page.inner_text("body")
                if "there was an error" in body_text.lower() or "please try again" in body_text.lower():
                    print(f"  ⚠️  Quizlet error detected on attempt {attempt} — retrying ...")
                    break
            except Exception:
                pass

        if study_guide_url:
            break
        elif attempt == 3:
            raise RuntimeError("Quizlet Generate failed 3 times — 'There was an error' kept appearing")

    time.sleep(2)
    print(f"  Study guide created: {study_guide_url}")

    # ── Now Edit the content to put EXACT original content ──
    print(f"  Opening Edit mode to replace AI content with original ...")

    # Navigate to the study guide page
    page.goto(study_guide_url, wait_until="domcontentloaded", timeout=30000)
    time.sleep(3)

    # Scroll down to reveal the floating bottom toolbar (Edit button is there)
    page.evaluate("window.scrollTo(0, 400)")
    time.sleep(1)

    # Try clicking Edit button via JavaScript (bypasses visibility check)
    clicked = page.evaluate("""() => {
        const buttons = Array.from(document.querySelectorAll("button"));
        const editBtn = buttons.find(b => b.textContent.trim() === "Edit");
        if (editBtn) { editBtn.click(); return true; }
        return false;
    }""")

    if not clicked:
        # Fallback: try locator with force
        try:
            page.locator("button:has-text('Edit')").last.click(force=True)
            clicked = True
        except Exception:
            pass

    if not clicked:
        print(f"  [!] Edit button not clickable — returning view URL")
        return study_guide_url

    time.sleep(3)
    print(f"  Edit mode opened: {page.url}")

    # Wait for contenteditable editor
    page.wait_for_selector("[contenteditable='true']", timeout=15000)
    time.sleep(1)

    # Get all contenteditable elements and use the main one
    editor = page.locator("[contenteditable='true']").first
    editor.scroll_into_view_if_needed()
    editor.click()
    time.sleep(0.5)

    # Use real Ctrl+A + Backspace so ProseMirror/TipTap deletes 100% of AI content
    for _ in range(3):
        page.keyboard.press("Control+a")
        time.sleep(0.2)
        page.keyboard.press("Backspace")
        time.sleep(0.3)
        if not editor.inner_text().strip():
            break

    if editor.inner_text().strip():
        editor.evaluate("""(el) => {
            el.focus();
            el.innerHTML = '<p><br></p>';
            el.dispatchEvent(new Event('input', { bubbles: true }));
        }""")
        time.sleep(0.3)
        editor.click()

    exact_content = f"{item.title}\n\n{item.description}"
    editor.evaluate("""(el, text) => {
        el.focus();
        const lines = text.split('\\n');
        for (let i = 0; i < lines.length; i++) {
            if (i > 0) document.execCommand('insertParagraph', false, null);
            if (lines[i]) document.execCommand('insertText', false, lines[i]);
        }
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
    }""", exact_content)
    time.sleep(1.5)
    print(f"  ✓ Exact content pasted ({len(exact_content):,} chars)")

    # Click Done button to save
    try:
        done_btn = page.locator("button:has-text('Done')").first
        if done_btn.is_visible():
            done_btn.click()
            time.sleep(2)
            print(f"  ✓ Saved!")
        else:
            # Try JS click
            page.evaluate("""() => {
                const btns = Array.from(document.querySelectorAll("button"));
                const done = btns.find(b => b.textContent.trim() === "Done");
                if (done) done.click();
            }""")
            time.sleep(2)
    except Exception as e:
        print(f"  [!] Done button issue: {e} — content may still be auto-saved")

    return study_guide_url


# ─── Main ─────────────────────────────────────────────────────────────────────
def main():
    print("=== Quizlet Study Guide Poster (Chrome CDP) ===\n")

    # Read Google Doc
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
        items = items[:args.limit]
        print(f"      Limited to {args.limit}")

    if not items:
        print("No items to post.")
        return

    # Connect to Sheet
    print("[2/4] Connecting to Google Sheet ...")
    logger = SheetLogger(
        sheet_url_or_id=SHEET_ID,
        service_account_file=Path(SERVICE_ACCOUNT),
    )
    posted_tab_ids, posted_titles = logger.load_posted_keys(site_key="quizlet")
    pending = [
        i
        for i in items
        if (i.tab_id not in posted_tab_ids if i.tab_id else i.title.lower() not in posted_titles)
    ]
    print(f"      {len(posted_tab_ids)} already done, {len(pending)} pending")

    if not pending:
        print("All done! Nothing to post.")
        return

    # Connect Chrome
    print(f"[3/4] Connecting to Chrome (port {args.port}) ...")
    from playwright.sync_api import sync_playwright
    results: list[PostResult] = []

    with sync_playwright() as p:
        try:
            browser = p.chromium.connect_over_cdp(CDP_URL, timeout=5000)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            print(f"      ✓ Connected to Chrome via CDP!\n")
        except Exception as e:
            print(f"      ✗ CDP connect failed: {e}")
            print("      Make sure Chrome is running with --remote-debugging-port=9222")
            print("      And you are logged in to Quizlet in that Chrome window")
            sys.exit(1)

        # Verify login
        page.goto("https://quizlet.com/latest", wait_until="domcontentloaded", timeout=20000)
        time.sleep(1)
        if "login" in page.url.lower():
            print("      ✗ Not logged in to Quizlet. Please log in first.")
            sys.exit(1)
        print(f"      ✓ Logged in to Quizlet!\n")

        print(f"      Mode: {'DRY-RUN' if args.dry_run else 'LIVE'} | Posts: {len(pending)} | Delay: {args.delay}s\n")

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
                    page.screenshot(path=str(shot_dir / f"quizlet_error_{idx}.png"), full_page=True)
                except Exception:
                    pass

            result = PostResult(
                site_key="quizlet",
                tab_id=item.tab_id,
                tab_name=item.tab_name,
                title=item.title,
                live_url=live_url,
                status=status,
            )
            results.append(result)

            # Save to sheet immediately
            if not args.dry_run and live_url:
                try:
                    logger.append_result(result)
                    print(f"           ✓ URL saved to Sheet")
                except Exception as e:
                    print(f"           [!] Sheet save failed: {e}")

            # Delay between posts
            if idx < len(pending) and args.delay > 0 and not args.dry_run:
                print(f"           ⏳ Waiting {args.delay}s ...")
                time.sleep(args.delay)

    # Summary
    ok  = sum(1 for r in results if "FAIL" not in r.status)
    err = sum(1 for r in results if "FAIL" in r.status)
    print(f"\n[4/4] Done! ✓ {ok} posted, ✗ {err} failed")
    if args.dry_run:
        print("      *** DRY-RUN — nothing actually posted. Remove --dry-run to go live. ***")


if __name__ == "__main__":
    main()

