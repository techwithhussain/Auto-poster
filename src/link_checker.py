"""Live URL health checker for verifying posted links in Google Sheets."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import gspread
import requests

from src.config import extract_google_sheet_info

HEADERS_HTTP = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
}

_BOT_SHIELD_DOMAINS = ("quizlet.com", "scribd.com", "goodreads.com", "ultimate-guitar.com")


def _is_bot_shield_403(url: str, resp) -> bool:
    low_url = url.lower()
    if any(dom in low_url for dom in _BOT_SHIELD_DOMAINS):
        return True
    hdrs = {str(k).lower(): str(v).lower() for k, v in getattr(resp, "headers", {}).items()}
    server = hdrs.get("server", "")
    if any(tok in server for tok in ("cloudflare", "cloudfront", "akamai", "fastly")):
        return True
    return any(k in hdrs for k in ("cf-ray", "cf-mitigated", "x-px-vid", "x-datadome"))


def check_single_url(url: str, timeout: float = 10.0) -> tuple[bool, str]:
    """Return (is_live, status_label) for a single HTTP(S) URL."""
    clean = url.strip()
    if not clean.startswith(("http://", "https://")):
        return False, "INVALID URL"

    try:
        resp = requests.head(clean, headers=HEADERS_HTTP, allow_redirects=True, timeout=timeout)
        if resp.status_code in (403, 405, 429):
            resp = requests.get(clean, headers=HEADERS_HTTP, allow_redirects=True, stream=True, timeout=timeout)
            resp.close()
        if 200 <= resp.status_code < 400:
            return True, f"LIVE ({resp.status_code})"
        if resp.status_code == 403 and _is_bot_shield_403(clean, resp):
            return True, "PROTECTED (403 - Bot Shield)"
        return False, f"DEAD ({resp.status_code})"
    except Exception as exc:
        return False, f"ERROR ({type(exc).__name__})"


def verify_sheet_links(
    sheet_url_or_id: str,
    sa_path: Path,
    log: Callable[[str], None],
    stop_event=None,
) -> tuple[int, int]:
    """Verify all Live URLs in Column F of the Google Sheet and write results to Column H."""
    from src.google_remote import use_remote_google

    if use_remote_google(sa_path):
        # Link verification writes per-cell results, which the current server proxy does not
        # support yet. Posting works via the server; this feature returns in the next update.
        log("ℹ️ Verify Links runs on the local setup only for now (coming to the server soon).")
        return 0, 0

    sheet_id, gid = extract_google_sheet_info(sheet_url_or_id)
    client = gspread.service_account(filename=str(sa_path))
    spreadsheet = client.open_by_key(sheet_id)
    if gid is not None:
        matched = [ws for ws in spreadsheet.worksheets() if ws.id == gid]
        ws = matched[0] if matched else spreadsheet.sheet1
    else:
        ws = spreadsheet.sheet1

    rows = ws.get_all_values()
    if len(rows) <= 1:
        log("ℹ️ Google Sheet has no posted URLs to verify.")
        return 0, 0

    # Ensure Column H header is "Link Check"
    header = rows[0]
    if len(header) < 8 or header[7].strip() != "Link Check":
        ws.update_cell(1, 8, "Link Check")

    ist = timezone(timedelta(hours=5, minutes=30))
    now_str = datetime.now(ist).strftime("%Y-%m-%d %H:%M IST")

    live_count = 0
    dead_count = 0
    total_urls = sum(1 for r in rows[1:] if len(r) >= 6 and r[5].strip().startswith("http"))
    checked = 0

    log(f"🔍 Verifying {total_urls} link(s) in Google Sheet ...")
    for row_idx, row in enumerate(rows[1:], start=2):
        if stop_event is not None and stop_event.is_set():
            log("⏹ Link verification stopped by user.")
            break
        if len(row) < 6:
            continue
        url = row[5].strip()
        if not url.startswith(("http://", "https://")):
            continue

        checked += 1
        is_live, label = check_single_url(url)
        if is_live:
            live_count += 1
            log(f"  ✓ [{checked}/{total_urls}] Row {row_idx}: {label} -> {url[:75]}")
        else:
            dead_count += 1
            log(f"  ✗ [{checked}/{total_urls}] Row {row_idx}: {label} -> {url[:75]}")

        try:
            ws.update_cell(row_idx, 8, f"{label} ({now_str})")
        except Exception as exc:
            log(f"  [!] Could not update Row {row_idx} in Sheet: {exc}")

    log(f"=== Link Check Complete: ✓ {live_count} LIVE, ✗ {dead_count} DEAD/ERROR ===")
    return live_count, dead_count

