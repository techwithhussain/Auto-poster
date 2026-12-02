"""Unit tests for license manager and GitHub auto-updater."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.config import PostItem, filter_items_by_range
from src.license_manager import (
    LICENSE_HEADERS,
    load_saved_license_key,
    save_license_key,
    verify_license_online,
)
from src.pdf_generator import create_pdf_from_post
from src.updater import apply_update_from_zip, get_local_version, parse_version


def test_parse_version_comparison():
    assert parse_version("v1.1.0") > parse_version("1.0.0")
    assert parse_version("1.2.0") > parse_version("1.1.9")
    assert parse_version("v2.0") == parse_version("2.0")


def test_license_save_and_load(tmp_path: Path):
    lic = tmp_path / ".license.json"
    save_license_key(lic, "KEY-1234")
    assert load_saved_license_key(lic) == "KEY-1234"


def test_verify_license_active_binds_machine(tmp_path: Path):
    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")

    ws = MagicMock()
    ws.get_all_values.return_value = [
        LICENSE_HEADERS,
        ["KEY-ABC", "Sahil", "ACTIVE", "", "2099-12-31", ""],
    ]
    client = MagicMock()
    client.open_by_key.return_value.sheet1 = ws

    with patch("src.license_manager.gspread.service_account", return_value=client):
        res = verify_license_online("KEY-ABC", sa, sheet_id="SHEET123", machine_id="PC-001")

    assert res.valid is True
    assert res.user_name == "Sahil"
    ws.update_cell.assert_called_once_with(2, 4, "PC-001")


def test_verify_license_blocked_and_wrong_machine(tmp_path: Path):
    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")

    ws = MagicMock()
    ws.get_all_values.return_value = [
        LICENSE_HEADERS,
        ["KEY-BLK", "User1", "BLOCKED", "PC-001", "", ""],
        ["KEY-EXP", "User2", "ACTIVE", "PC-001", "2020-01-01", ""],
        ["KEY-MCH", "User3", "ACTIVE", "OTHER-PC", "", ""],
    ]
    client = MagicMock()
    client.open_by_key.return_value.sheet1 = ws

    with patch("src.license_manager.gspread.service_account", return_value=client):
        r1 = verify_license_online("KEY-BLK", sa, sheet_id="S", machine_id="PC-001")
        r2 = verify_license_online("KEY-EXP", sa, sheet_id="S", machine_id="PC-001")
        r3 = verify_license_online("KEY-MCH", sa, sheet_id="S", machine_id="PC-001")
        r4 = verify_license_online("UNKNOWN", sa, sheet_id="S", machine_id="PC-001")

    assert r1.valid is False and "BLOCKED" in r1.message
    assert r2.valid is False and "expired" in r2.message.lower()
    assert r3.valid is False and "another PC" in r3.message
    assert r4.valid is False and "Invalid" in r4.message


def test_apply_update_preserves_secrets(tmp_path: Path):
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    (app_dir / ".env").write_text("SECRET=keep_me\n", encoding="utf-8")
    (app_dir / "service_account.json").write_text('{"keep": true}', encoding="utf-8")
    (app_dir / ".license.json").write_text('{"license_key": "MY-KEY"}', encoding="utf-8")
    (app_dir / "version.json").write_text(json.dumps({"version": "1.0.0"}), encoding="utf-8")

    # Build a fake GitHub archive zip
    zip_path = tmp_path / "release.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("repo-main/version.json", json.dumps({"version": "1.2.0"}))
        zf.writestr("repo-main/.env", "SECRET=OVERWRITE_BAD\n")
        zf.writestr("repo-main/app.py", "# new version\n")

    fake_resp = MagicMock()
    fake_resp.iter_content.return_value = [zip_path.read_bytes()]
    fake_resp.__enter__.return_value = fake_resp
    fake_resp.__exit__.return_value = False

    with patch("src.updater.requests.get", return_value=fake_resp):
        ok, _msg = apply_update_from_zip(app_dir, "https://example.com/release.zip")

    assert ok is True
    assert get_local_version(app_dir) == "1.2.0"
    assert (app_dir / ".env").read_text(encoding="utf-8") == "SECRET=keep_me\n"
    assert (app_dir / "service_account.json").read_text(encoding="utf-8") == '{"keep": true}'
    assert (app_dir / ".license.json").read_text(encoding="utf-8") == '{"license_key": "MY-KEY"}'
    assert (app_dir / "app.py").read_text(encoding="utf-8") == "# new version\n"


def test_filter_items_by_range():
    items = [PostItem(tab_id=f"t.{i}", tab_name=f"Tab {i}", title=f"T{i}", description="D") for i in range(1, 11)]
    assert len(filter_items_by_range(items, 0, 0)) == 10
    assert [i.tab_name for i in filter_items_by_range(items, 3, 5)] == ["Tab 3", "Tab 4", "Tab 5"]
    assert [i.tab_name for i in filter_items_by_range(items, 8, 0)] == ["Tab 8", "Tab 9", "Tab 10"]
    assert [i.tab_name for i in filter_items_by_range(items, 0, 2)] == ["Tab 1", "Tab 2"]
    assert [i.tab_name for i in filter_items_by_range(items, 4, 4)] == ["Tab 4"]


def test_create_pdf_from_post(tmp_path: Path):
    pdf_path = create_pdf_from_post(
        title="Test Airline: Guide & Tips ✈️",
        body="Line 1: Hello world\n\nLine 2: Bullet • Item — Done",
        output_dir=tmp_path,
        prefix="Tab 1",
    )
    assert pdf_path.exists()
    assert pdf_path.suffix == ".pdf"
    assert pdf_path.stat().st_size > 500

