"""
Direct Odoo API-based poster — no browser needed!

Uses Odoo's JSON-RPC API to:
1. Login and get session cookie
2. Create forum posts directly via API

USAGE:
    python scripts\post_via_api.py --dry-run --limit 2
    python scripts\post_via_api.py --limit 5 --delay 5
"""

from __future__ import annotations
import argparse, json, os, sys, time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

from src.google_docs_reader import load_posts_from_google_doc
from src.google_sheets_writer import SheetLogger
from src.config import PostItem, PostResult

# ─── Config ───────────────────────────────────────────────────────────────────
BASE_URL  = "https://www.odoo.com"
FORUM_ID  = 1          # forum/help-1 → id=1
EMAIL     = os.getenv("ODOO_EMAIL",    "karl100@sparkance.com")
PASSWORD  = os.getenv("ODOO_PASSWORD", "polk1234@@")
SHEET_ID  = os.getenv("GOOGLE_SHEET_ID", "1SPwnjQ2TcI4qnZl9YZSIN4XwvSs55BxF1-xHw7T3KzY")
DOC_ID    = os.getenv("GOOGLE_DOC_ID",   "13BhjMkAt3mCi-E_5ODkbEq5xfA4pgXDfSOxiTtZHBrg")
SERVICE_ACCOUNT = str(ROOT / "service_account.json")

# ─── Args ─────────────────────────────────────────────────────────────────────
parser = argparse.ArgumentParser()
parser.add_argument("--dry-run", action="store_true")
parser.add_argument("--limit",   type=int,   default=0)
parser.add_argument("--delay",   type=float, default=5.0)
parser.add_argument("--tab",     type=int,   default=0)
args = parser.parse_args()


# ─── Odoo API Session ─────────────────────────────────────────────────────────
import requests

class OdooSession:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.session  = requests.Session()
        self.session.headers.update({
            "Content-Type": "application/json",
            "User-Agent":   "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        })
        self.csrf_token = None
        self.uid        = None

    def login(self, email: str, password: str) -> bool:
        """Login via JSON-RPC and get session cookie."""
        payload = {
            "jsonrpc": "2.0",
            "method":  "call",
            "id":      1,
            "params": {
                "db":       False,
                "login":    email,
                "password": password,
            }
        }
        resp = self.session.post(
            f"{self.base_url}/web/session/authenticate",
            json=payload,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()

        if "error" in data:
            raise RuntimeError(f"Login failed: {data['error']['data']['message']}")

        result = data.get("result", {})
        self.uid = result.get("uid")
        if not self.uid:
            raise RuntimeError("Login failed — check email/password")

        # Get CSRF token from session info
        self.csrf_token = result.get("session_token") or self._get_csrf()
        return True

    def _get_csrf(self) -> str:
        """Fetch CSRF token from a page."""
        resp = self.session.get(f"{self.base_url}/forum/help-1/ask", timeout=30)
        import re
        m = re.search(r'"csrf_token":\s*"([^"]+)"', resp.text)
        return m.group(1) if m else ""

    def create_forum_post(self, forum_id: int, title: str, content: str) -> dict:
        """Create a forum post via JSON-RPC."""
        payload = {
            "jsonrpc": "2.0",
            "method":  "call",
            "id":      2,
            "params": {
                "model":  "forum.post",
                "method": "create",
                "args": [{
                    "forum_id":    forum_id,
                    "name":        title,
                    "content":     f"<p>{content.replace(chr(10), '</p><p>')}</p>",
                    "post_type":   "question",
                    "can_be_seen_by": "everyone",
                }],
                "kwargs": {},
            }
        }
        resp = self.session.post(
            f"{self.base_url}/web/dataset/call_kw",
            json=payload,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        if "error" in data:
            raise RuntimeError(f"Post failed: {data['error']['data']['message']}")
        return data.get("result")

    def get_post_url(self, post_id: int) -> str:
        """Get the public URL of a forum post."""
        payload = {
            "jsonrpc": "2.0",
            "method":  "call",
            "id":      3,
            "params": {
                "model":  "forum.post",
                "method": "read",
                "args":   [[post_id], ["website_url", "name"]],
                "kwargs": {},
            }
        }
        resp = self.session.post(
            f"{self.base_url}/web/dataset/call_kw",
            json=payload,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        result = data.get("result", [{}])
        if result:
            url = result[0].get("website_url", "")
            return f"{self.base_url}{url}" if url.startswith("/") else url
        return f"{self.base_url}/forum/help-1/{post_id}"


# ─── Main ─────────────────────────────────────────────────────────────────────
def main():
    print("=== Odoo Forum Poster (Direct API Mode) ===\n")

    # Read posts
    print("[1/4] Reading Google Doc tabs ...")
    items = load_posts_from_google_doc(
        doc_url_or_id=DOC_ID,
        service_account_file=Path(SERVICE_ACCOUNT),
    )
    print(f"      Found {len(items)} tabs")

    if args.tab:
        items = [i for i in items if items.index(i) + 1 == args.tab]

    if args.limit:
        items = items[:args.limit]
        print(f"      Limited to {args.limit}")

    # Sheet
    print("[2/4] Connecting to Google Sheet ...")
    logger = SheetLogger(
        sheet_url_or_id=SHEET_ID,
        service_account_file=Path(SERVICE_ACCOUNT),
    )
    _, posted_titles = logger.load_posted_keys()
    pending = [i for i in items if i.title.lower() not in posted_titles]
    print(f"      {len(posted_titles)} already posted, {len(pending)} pending")

    if not pending:
        print("All done! Nothing to post.")
        return

    # Login
    print(f"[3/4] Logging in to {BASE_URL} ...")
    odoo = OdooSession(BASE_URL)
    try:
        odoo.login(EMAIL, PASSWORD)
        print(f"      ✓ Logged in as uid={odoo.uid}")
    except Exception as e:
        print(f"      ✗ Login failed: {e}")
        sys.exit(1)

    print(f"\n      Mode: {'DRY-RUN' if args.dry_run else 'LIVE'} | Posts: {len(pending)} | Delay: {args.delay}s\n")

    results: list[PostResult] = []

    for idx, item in enumerate(pending, start=1):
        print(f"[{idx}/{len(pending)}] {item.title[:70]}")
        started = time.monotonic()
        try:
            if args.dry_run:
                live_url = f"DRY_RUN://{BASE_URL}/forum/help-1/ask"
                status   = "DRY_RUN"
                elapsed  = time.monotonic() - started
                print(f"           ✓ DRY-RUN in {elapsed:.1f}s")
            else:
                post_id  = odoo.create_forum_post(FORUM_ID, item.title, item.description)
                live_url = odoo.get_post_url(post_id)
                elapsed  = time.monotonic() - started
                status   = "POSTED"
                print(f"           ✓ POSTED in {elapsed:.1f}s → {live_url}")
        except Exception as exc:
            elapsed  = time.monotonic() - started
            live_url = ""
            status   = f"FAILED: {exc}"
            print(f"           ✗ FAILED ({elapsed:.1f}s): {exc}")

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

    ok  = sum(1 for r in results if "FAIL" not in r.status)
    err = sum(1 for r in results if "FAIL" in r.status)
    print(f"\n[4/4] Done! ✓ {ok} posted, ✗ {err} failed")
    if args.dry_run:
        print("      *** DRY-RUN — nothing actually posted ***")
        print("      Remove --dry-run to post for real.")


if __name__ == "__main__":
    main()

