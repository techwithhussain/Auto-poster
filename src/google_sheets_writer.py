"""Google Sheets logger and duplicate-tracking helper."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import gspread

from src.config import PostResult, extract_google_sheet_info

HEADERS = ["Timestamp", "Site", "Tab ID", "Tab Name", "Title", "Live URL", "Status"]


class SheetLogger:
    """Reads existing posted keys and appends live URLs to a Google Sheet."""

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
        rows = self.worksheet.get_all_values()
        if len(rows) <= 1:
            return set(), set()

        tab_ids: set[str] = set()
        titles: set[str] = set()
        for row in rows[1:]:
            if len(row) < 6:
                continue
            row_site = row[1].strip()
            if site_key is not None and row_site != site_key:
                continue
            tab_id = row[2].strip()
            title = row[4].strip()
            live_url = row[5].strip()
            if live_url:
                if tab_id:
                    tab_ids.add(tab_id)
                if title:
                    titles.add(title.lower())
        return tab_ids, titles

    def append_result(self, result: PostResult) -> None:
        """Append one PostResult row to the worksheet."""
        ist = timezone(timedelta(hours=5, minutes=30))
        timestamp = datetime.now(ist).strftime("%Y-%m-%d %H:%M:%S IST")
        row = [
            timestamp,
            result.site_key,
            result.tab_id,
            result.tab_name,
            result.title,
            result.live_url,
            result.status,
        ]
        self.worksheet.append_row(row, value_input_option="USER_ENTERED")

