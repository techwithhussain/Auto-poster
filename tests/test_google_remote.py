"""Server-proxy mode: mode detection, RemoteGoogle client, and the remote Sheet logger."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.config import PostResult
from src.google_docs_reader import load_posts_from_google_doc_remote
from src.google_remote import RemoteGoogle, RemoteGoogleError, use_remote_google
from src.google_sheets_writer import RemoteSheetLogger

MISSING = Path("does-not-exist-service_account.json")


def test_mode_default_is_remote_when_url_configured(monkeypatch):
    monkeypatch.delenv("GOOGLE_LOCAL", raising=False)
    monkeypatch.delenv("GOOGLE_REMOTE", raising=False)
    # DEFAULT_LICENSE_API_URL is built in, so the default is remote even if a key file exists.
    assert use_remote_google(MISSING) is True


def test_google_local_forces_local(monkeypatch):
    monkeypatch.setenv("GOOGLE_LOCAL", "1")
    assert use_remote_google(MISSING) is False


def test_google_remote_forces_remote(monkeypatch):
    monkeypatch.delenv("GOOGLE_LOCAL", raising=False)
    monkeypatch.setenv("GOOGLE_REMOTE", "1")
    assert use_remote_google(Path(__file__)) is True


def test_local_when_no_server_url(monkeypatch):
    monkeypatch.delenv("GOOGLE_LOCAL", raising=False)
    monkeypatch.delenv("GOOGLE_REMOTE", raising=False)
    monkeypatch.setattr("src.google_remote.get_license_api_url", lambda: "")
    assert use_remote_google(MISSING) is False


def _fake_response(payload):
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = payload
    return resp


def test_remote_client_sends_secret_and_action():
    client = RemoteGoogle(api_url="https://script/exec", secret="S3CRET")
    captured = {}

    def fake_post(url, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        return _fake_response({"ok": True, "values": [["a"]]})

    with patch("src.google_remote.requests.post", side_effect=fake_post):
        vals = client.sheet_values("SHEET1", gid=42)
    assert vals == [["a"]]
    assert captured["json"]["secret"] == "S3CRET"
    assert captured["json"]["action"] == "sheet_values"
    assert captured["json"]["gid"] == 42


def test_remote_client_raises_on_server_error():
    client = RemoteGoogle(api_url="https://script/exec", secret="x")
    with patch("src.google_remote.requests.post", return_value=_fake_response({"ok": False, "message": "no access"})):
        with pytest.raises(RemoteGoogleError, match="no access"):
            client.doc_get("DOC1")


def test_remote_client_requires_url(monkeypatch):
    monkeypatch.setattr("src.google_remote.get_license_api_url", lambda: "")
    with pytest.raises(RemoteGoogleError):
        RemoteGoogle(api_url="", secret="x")


class _FakeRemote:
    """In-memory stand-in for RemoteGoogle used to drive RemoteSheetLogger."""

    def __init__(self, rows):
        self.rows = rows
        self.appended = []

    def sheet_values(self, sheet_id, gid=None):
        return self.rows

    def sheet_append(self, sheet_id, row, gid=None):
        self.appended.append(row)
        self.rows.append(row)


def test_remote_sheet_logger_reads_and_writes():
    header = ["Timestamp", "Site", "Tab ID", "Tab Name", "Title", "Live URL", "Status"]
    rows = [header, ["ts", "quizlet", "doc:A|t.0", "Tab", "Old", "https://x/1", "POSTED"]]
    logger = RemoteSheetLogger("https://docs.google.com/spreadsheets/d/SHEETID0000000000000/edit", remote=_FakeRemote(rows))

    index = logger.load_posted_index("quizlet")
    assert "doc:A|t.0" in index.keys

    logger.append_result(PostResult("quizlet", "doc:B|t.0", "Tab", "New", "https://x/2", "POSTED"))
    assert logger.remote.appended[-1][5] == "https://x/2"


def test_remote_sheet_logger_writes_headers_when_empty():
    logger = RemoteSheetLogger("https://docs.google.com/spreadsheets/d/SHEETID0000000000000/edit", remote=_FakeRemote([]))
    assert logger.remote.appended and logger.remote.appended[0][0] == "Timestamp"


def test_remote_doc_loader_parses_tabs():
    document = {
        "tabs": [
            {
                "tabProperties": {"tabId": "t.0", "title": "Tab 1"},
                "documentTab": {
                    "body": {
                        "content": [
                            {"paragraph": {"elements": [{"textRun": {"content": "My Title\n"}}]}},
                            {"paragraph": {"elements": [{"textRun": {"content": "Body line\n"}}]}},
                        ]
                    }
                },
            }
        ]
    }
    remote = MagicMock()
    remote.doc_get.return_value = document
    items = load_posts_from_google_doc_remote(
        "https://docs.google.com/document/d/DOCID123/edit", remote=remote
    )
    assert len(items) == 1
    assert items[0].title == "My Title"
    assert items[0].source_id == "doc:DOCID123"
    remote.doc_get.assert_called_once_with("DOCID123")
