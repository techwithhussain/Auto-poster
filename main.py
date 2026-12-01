"""CLI entry point for multi-site Google Docs -> Forum -> Google Sheets automation."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv

from src.config import PostResult, load_site_profile
from src.google_docs_reader import load_posts_from_google_doc, load_posts_from_local_file
from src.google_sheets_writer import SheetLogger
from src.poster import ForumPoster

ROOT_DIR = Path(__file__).resolve().parent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Automate reading Google Doc tabs, posting to a forum site, and logging live URLs to Google Sheets."
    )
    parser.add_argument("--site", default="odoo_help", help="Site profile key in sites.yaml (default: odoo_help)")
    parser.add_argument("--doc", default=None, help="Google Doc URL or ID (falls back to DEFAULT_DOC_URL in .env)")
    parser.add_argument("--sheet", default=None, help="Google Sheet URL or ID (falls back to DEFAULT_SHEET_URL in .env)")
    parser.add_argument("--input-file", type=Path, default=None, help="Optional local .json or .csv file instead of Google Docs")
    parser.add_argument("--login-url", default=None, help="Override login URL without editing sites.yaml")
    parser.add_argument("--ask-url", default=None, help="Override forum ask/post URL without editing sites.yaml")
    parser.add_argument("--email", default=None, help="Override login email for this run")
    parser.add_argument("--password", default=None, help="Override login password for this run")
    parser.add_argument("--delay", type=float, default=3.0, help="Seconds to wait between posts (default: 3.0)")
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of posts to publish in this run")
    parser.add_argument("--headed", action="store_true", help="Show the browser window while running")
    parser.add_argument("--setup-login", action="store_true", help="Log in once and save browser session, then exit")
    parser.add_argument("--dry-run", action="store_true", help="Parse content and test form fill without submitting or writing to Sheets")
    parser.add_argument("--force", action="store_true", help="Post tabs even if their Tab ID or Title already has a URL in the Sheet")
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv(ROOT_DIR / ".env", override=False)
    args = build_parser().parse_args(argv)

    profile = load_site_profile(
        args.site,
        ROOT_DIR / "sites.yaml",
        env_path=ROOT_DIR / ".env",
        login_url_override=args.login_url,
        ask_url_override=args.ask_url,
        email_override=args.email,
        password_override=args.password,
    )

    poster = ForumPoster(
        profile,
        sessions_dir=ROOT_DIR / "sessions",
        screenshots_dir=ROOT_DIR / "debug_screenshots",
        headed=args.headed,
    )

    if args.setup_login:
        poster.setup_login()
        return 0

    sa_file = Path(os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "service_account.json"))
    if not sa_file.is_absolute():
        sa_file = ROOT_DIR / sa_file

    # 1. Load posts from local file or Google Doc tabs
    if args.input_file:
        items = load_posts_from_local_file(args.input_file)
    else:
        doc_source = args.doc or os.getenv("DEFAULT_DOC_URL")
        if not doc_source:
            raise ValueError("Provide --doc <URL_OR_ID> or set DEFAULT_DOC_URL in .env")
        items = load_posts_from_google_doc(doc_source, sa_file)

    print(f"Loaded {len(items)} post item(s).")

    # 2. Initialize Google Sheet logger (skip in dry-run if no sheet/service account configured yet)
    sheet_logger: SheetLogger | None = None
    sheet_source = args.sheet or os.getenv("DEFAULT_SHEET_URL")
    if sheet_source and sa_file.exists():
        sheet_logger = SheetLogger(sheet_source, sa_file)
        if not args.force:
            posted_ids, posted_titles = sheet_logger.load_posted_keys()
            before = len(items)
            items = [
                item
                for item in items
                if item.tab_id not in posted_ids and item.title.lower() not in posted_titles
            ]
            skipped = before - len(items)
            if skipped:
                print(f"Skipped {skipped} already-posted item(s) found in Google Sheet.")
    elif not args.dry_run:
        if not sheet_source:
            raise ValueError("Provide --sheet <URL_OR_ID> or set DEFAULT_SHEET_URL in .env")
        raise FileNotFoundError(
            f"Service account JSON not found at {sa_file}. Cannot write live URLs to Google Sheet."
        )

    if args.limit is not None:
        items = items[: args.limit]

    if not items:
        print("Nothing new to post.")
        return 0

    def _on_posted(result: PostResult) -> None:
        if sheet_logger is not None:
            sheet_logger.append_result(result)

    results = poster.publish_batch(
        items,
        delay_seconds=args.delay,
        dry_run=args.dry_run,
        on_posted=_on_posted,
    )

    posted_count = sum(1 for r in results if r.status == "POSTED")
    failed_count = sum(1 for r in results if r.status.startswith("FAILED"))
    print(f"\nDone. Posted: {posted_count}, Failed: {failed_count}, Total processed: {len(results)}")
    return 1 if failed_count else 0


if __name__ == "__main__":
    raise SystemExit(main())

