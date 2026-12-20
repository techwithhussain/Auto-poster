"""Google Sheets logger and duplicate-tracking helper.

Two backends share one interface (load_posted_index / load_posted_keys / append_result):
  * SheetLogger        — direct gspread access using a local service_account.json (dev).
  * RemoteSheetLogger  — via the Apps Script proxy; no key on the client (installed users).
Use open_sheet_logger() to get the right one for the current environment.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import gspread

from src.config import PostItem, PostResult, extract_google_sheet_info, posted_key

HEADERS = ["Timestamp", "Site", "Tab ID", "Tab Name", "Title", "Live URL", "Status"]


def _norm_title(title: str) -> str:
    return title.strip().lower()


@dataclass
class PostedIndex:
    """What is already posted for one site, built from the Sheet.

    New rows store '<source>|<tab_id>'. Older rows store only the bare tab_id (e.g. 't.0'),
    which is shared by every Google Doc, so for those an item only counts as posted when the
    tab_id AND the title both match.
    """

    keys: set[str] = field(default_factory=set)
    legacy: dict[str, set[str]] = field(default_factory=dict)
    titles: set[str] = field(default_factory=set)

    def is_posted(self, item: PostItem) -> bool:
        if not item.tab_id:
            return _norm_title(item.title) in self.titles
        if posted_key(item) in self.keys:
            return True
        legacy_titles = self.legacy.get(item.tab_id)
        if legacy_titles is None:
            return False
        if item.source_id:
            return _norm_title(item.title) in legacy_titles
        return True

    def pending(self, items: list[PostItem]) -> list[PostItem]:
        return [i for i in items if not self.is_posted(i)]


def build_posted_index(rows: list[list[str]], site_key: str | None = None) -> PostedIndex:
    """Build a PostedIndex from raw sheet rows (row 0 is the header)."""
    index = PostedIndex()
    for row in rows[1:]:
        if len(row) < 6:
            continue
        if site_key is not None and row[1].strip() != site_key:
            continue
        tab_id, title, live_url = row[2].strip(), row[4].strip(), row[5].strip()
        if not live_url:
            continue
        if title:
            index.titles.add(_norm_title(title))
        if not tab_id:
            continue
        if "|" in tab_id:
            index.keys.add(tab_id)
        else:
            index.legacy.setdefault(tab_id, set()).add(_norm_title(title))
    return index


def build_posted_keys(rows: list[list[str]], site_key: str | None = None) -> tuple[set[str], set[str]]:
    """Return (posted_tab_ids, posted_titles) from raw sheet rows (row 0 is the header)."""
    tab_ids: set[str] = set()
    titles: set[str] = set()
    for row in rows[1:]:
        if len(row) < 6:
            continue
        if site_key is not None and row[1].strip() != site_key:
            continue
        tab_id, title, live_url = row[2].strip(), row[4].strip(), row[5].strip()
        if not live_url:
            continue
        if tab_id:
            tab_ids.add(tab_id)
        if title:
            titles.add(title.lower())
    return tab_ids, titles


def _result_row(result: PostResult) -> list[str]:
    """Build the sheet row for one PostResult (IST timestamp)."""
    ist = timezone(timedelta(hours=5, minutes=30))
    timestamp = datetime.now(ist).strftime("%Y-%m-%d %H:%M:%S IST")
    return [
        timestamp,
        result.site_key,
        result.tab_id,
        result.tab_name,
        result.title,
        result.live_url,
        result.status,
    ]


class SheetLogger:
    """Reads existing posted keys and appends live URLs to a Google Sheet (local key)."""

    def __init__(self, sheet_url_or_id: str, service_account_file: Path) -> None:
        if not service_account_file.exists():
            raise FileNotFoundError(
                f"Service account JSON not found at {service_account_file}. "
                "See README.md for setup instructions."
            )
        sheet_id, gid = extract_google_sheet_info(sheet_url_or_id)
        client = gspread.service_account(filename=str(service_account_file))
        spreadsheet = client.open_by_key(sheet_id)

        if gid is not None:
            matched = [ws for ws in spreadsheet.worksheets() if ws.id == gid]
            self.worksheet = matched[0] if matched else spreadsheet.sheet1
        else:
            self.worksheet = spreadsheet.sheet1

        self._ensure_headers()

    def _ensure_headers(self) -> None:
        first_row = self.worksheet.row_values(1)
        if not first_row:
            self.worksheet.append_row(HEADERS, value_input_option="USER_ENTERED")

    def load_posted_keys(self, site_key: str | None = None) -> tuple[set[str], set[str]]:
        """Return (posted_tab_ids, posted_titles) for rows with a live URL."""
        return build_posted_keys(self.worksheet.get_all_values(), site_key)

    def load_posted_index(self, site_key: str | None = None) -> PostedIndex:
        """Return a PostedIndex for rows (optionally of one site) that have a live URL."""
        return build_posted_index(self.worksheet.get_all_values(), site_key)

    def append_result(self, result: PostResult) -> None:
        """Append one PostResult row to the worksheet.

        RAW: store text exactly as given, so a title like "+10 tips" or "=Guide" is never
        turned into a number/formula (which also broke the duplicate check).
        """
        self.worksheet.append_row(_result_row(result), value_input_option="RAW")


class RemoteSheetLogger:
    """Same interface as SheetLogger, but all access goes through the Apps Script proxy."""

    def __init__(self, sheet_url_or_id: str, remote=None) -> None:
        from src.google_remote import RemoteGoogle  # lazy import to avoid cycles

        self.sheet_id, self.gid = extract_google_sheet_info(sheet_url_or_id)
        self.remote = remote or RemoteGoogle()
        self._ensure_headers()

    def _all_rows(self) -> list[list[str]]:
        return self.remote.sheet_values(self.sheet_id, self.gid)

    def _ensure_headers(self) -> None:
        rows = self._all_rows()
        if not rows or not any(cell.strip() for cell in (rows[0] if rows else [])):
            self.remote.sheet_append(self.sheet_id, HEADERS, self.gid)

    def load_posted_keys(self, site_key: str | None = None) -> tuple[set[str], set[str]]:
        return build_posted_keys(self._all_rows(), site_key)

    def load_posted_index(self, site_key: str | None = None) -> PostedIndex:
        return build_posted_index(self._all_rows(), site_key)

    def append_result(self, result: PostResult) -> None:
        self.remote.sheet_append(self.sheet_id, _result_row(result), self.gid)


def open_sheet_logger(sheet_url_or_id: str, service_account_file: Path):
    """Return a SheetLogger (local key) or RemoteSheetLogger (proxy) for the environment."""
    from src.google_remote import use_remote_google

    if use_remote_google(service_account_file):
        return RemoteSheetLogger(sheet_url_or_id)
    return SheetLogger(sheet_url_or_id, service_account_file)
