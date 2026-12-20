"""Duplicate tracking across Docs/folders, Sheet writes and release manifest consistency."""

from __future__ import annotations

import json
import re
from pathlib import Path

from src.config import PostItem, posted_key
from src.content_sources import load_posts_from_local_folder
from src.google_sheets_writer import PostedIndex, SheetLogger

ROOT = Path(__file__).resolve().parent.parent
HEAD = ["Timestamp", "Site", "Tab ID", "Tab Name", "Title", "Live URL", "Status"]


class _FakeWorksheet:
    def __init__(self, rows):
        self.rows = [HEAD, *rows]
        self.appended = []

    def get_all_values(self):
        return self.rows

    def append_row(self, row, value_input_option=None):
        self.appended.append((row, value_input_option))


def _logger(rows) -> SheetLogger:
    lg = SheetLogger.__new__(SheetLogger)
    lg.worksheet = _FakeWorksheet(rows)
    return lg


def _item(tab_id, title, source=""):
    return PostItem(tab_id=tab_id, tab_name="Tab", title=title, description="Body", source_id=source)


def test_new_doc_first_tab_not_skipped_by_old_doc():
    # Yesterday's Doc posted t.0 (new-style row); today's Doc also starts at t.0
    rows = [["ts", "quizlet", "doc:OLD|t.0", "Tab 1", "Old post", "https://x/1", "POSTED"]]
    index = _logger(rows).load_posted_index("quizlet")
    today = _item("t.0", "Brand new post", "doc:NEW")
    assert index.pending([today]) == [today]
    assert index.is_posted(_item("t.0", "Old post", "doc:OLD"))


def test_legacy_rows_match_only_when_title_also_matches():
    # Rows written before this fix only have the bare tab id
    rows = [["ts", "quizlet", "t.0", "Tab 1", "Old Post", "https://x/1", "POSTED"]]
    index = _logger(rows).load_posted_index("quizlet")
    assert index.is_posted(_item("t.0", "old post", "doc:SAME"))  # same Doc re-run -> still skipped
    assert not index.is_posted(_item("t.0", "Different post", "doc:NEW"))  # new Doc -> posted


def test_index_is_per_site_and_needs_live_url():
    rows = [
        ["ts", "scribd", "doc:A|t.1", "T", "Post", "https://x/2", "POSTED"],
        ["ts", "quizlet", "doc:A|t.2", "T", "Post 2", "", "FAILED"],
    ]
    index = _logger(rows).load_posted_index("quizlet")
    assert not index.is_posted(_item("t.1", "Post", "doc:A"))
    assert not index.is_posted(_item("t.2", "Post 2", "doc:A"))


def test_items_without_tab_id_fall_back_to_title():
    index = PostedIndex(titles={"hello"})
    assert index.is_posted(_item("", "Hello "))
    assert not index.is_posted(_item("", "Other"))


def test_posted_key_format():
    assert posted_key(_item("t.0", "x", "doc:ABC")) == "doc:ABC|t.0"
    assert posted_key(_item("t.0", "x")) == "t.0"


def test_local_folders_with_same_filenames_are_distinct(tmp_path):
    a, b = tmp_path / "day1", tmp_path / "day2"
    for folder, text in ((a, "Day one\nbody"), (b, "Day two\nbody")):
        folder.mkdir()
        (folder / "1.txt").write_text(text, encoding="utf-8")
    item_a = load_posts_from_local_folder(a)[0]
    item_b = load_posts_from_local_folder(b)[0]
    assert item_a.tab_id == item_b.tab_id == "local:1.txt"  # plugins rely on this prefix
    assert posted_key(item_a) != posted_key(item_b)
    rows = [["ts", "scribd", posted_key(item_a), "1.txt", item_a.title, "https://x/3", "POSTED"]]
    index = _logger(rows).load_posted_index("scribd")
    assert index.is_posted(item_a) and not index.is_posted(item_b)


def test_append_result_writes_raw_text():
    from src.config import PostResult

    lg = _logger([])
    lg.append_result(PostResult("quizlet", "doc:A|t.0", "Tab", "+10 tips =guide", "https://x", "POSTED"))
    row, mode = lg.worksheet.appended[0]
    assert mode == "RAW"
    assert row[4] == "+10 tips =guide"


def test_release_manifest_is_consistent():
    """version.json, the installer script and installer_url must all name the same version."""
    manifest = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    version = manifest["version"]
    iss = (ROOT / "AutoPosterPro.iss").read_text(encoding="utf-8")
    assert re.search(rf"^AppVersion={re.escape(version)}\s*$", iss, re.M), "AutoPosterPro.iss AppVersion differs"
    installer_url = manifest.get("installer_url", "")
    assert installer_url, "installer_url missing: installed .exe users would not get app/UI changes"
    assert f"/v{version}/" in installer_url, "installer_url points at a different release than version"
