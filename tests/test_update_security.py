"""Update integrity: checksums are parsed and enforced before an update is applied."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.updater import (
    UpdateInfo,
    _sha256_of_file,
    apply_installer_update,
    apply_update_from_zip,
    check_for_updates,
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_zip(path: Path, inner_name: str, payload: bytes) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(f"Auto-poster-main/{inner_name}", payload)


def test_check_for_updates_reads_hash_fields(tmp_path):
    (tmp_path / "version.json").write_text(json.dumps({"version": "1.0.0"}), encoding="utf-8")
    manifest = {
        "version": "1.1.0",
        "installer_url": "https://github.com/techwithhussain/Auto-poster/releases/download/v1.1.0/AutoPosterPro_Setup.exe",
        "installer_sha256": "ABC123",
        "zip_sha256": "DEF456",
    }
    resp = MagicMock(status_code=200)
    resp.json.return_value = manifest
    resp.raise_for_status.return_value = None
    with patch("src.updater.requests.get", return_value=resp):
        info = check_for_updates(tmp_path, manifest_url="https://example.com/version.json")
    assert info.available
    assert info.installer_sha256 == "abc123"  # normalised to lowercase
    assert info.zip_sha256 == "def456"


def test_force_update_flag_parsed(tmp_path):
    (tmp_path / "version.json").write_text(json.dumps({"version": "1.0.0"}), encoding="utf-8")
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"version": "2.0.0", "force_update": True}
    resp.raise_for_status.return_value = None
    with patch("src.updater.requests.get", return_value=resp):
        info = check_for_updates(tmp_path, manifest_url="https://example.com/version.json")
    assert info.available and info.force_update is True


def test_zip_update_rejected_on_hash_mismatch(tmp_path):
    zip_file = tmp_path / "update.zip"
    _make_zip(zip_file, "marker.txt", b"real-payload")

    def fake_get(url, **kwargs):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.iter_content.return_value = [zip_file.read_bytes()]
        resp.__enter__ = lambda s: s
        resp.__exit__ = lambda s, *a: False
        return resp

    root = tmp_path / "app"
    root.mkdir()
    with patch("src.updater.requests.get", side_effect=fake_get):
        ok, msg = apply_update_from_zip(root, "https://host/u.zip", expected_sha256="0" * 64)
    assert not ok and "checksum" in msg.lower()
    assert not (root / "marker.txt").exists()  # nothing was written


def test_zip_update_applies_on_hash_match(tmp_path):
    zip_file = tmp_path / "update.zip"
    _make_zip(zip_file, "marker.txt", b"real-payload")
    good_hash = _sha(zip_file.read_bytes())

    def fake_get(url, **kwargs):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.iter_content.return_value = [zip_file.read_bytes()]
        resp.__enter__ = lambda s: s
        resp.__exit__ = lambda s, *a: False
        return resp

    root = tmp_path / "app"
    root.mkdir()
    with patch("src.updater.requests.get", side_effect=fake_get):
        ok, msg = apply_update_from_zip(root, "https://host/u.zip", expected_sha256=good_hash)
    assert ok, msg
    assert (root / "marker.txt").read_bytes() == b"real-payload"


def test_installer_update_rejected_on_hash_mismatch(tmp_path):
    payload = b"MZ fake installer"

    def fake_get(url, **kwargs):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.iter_content.return_value = [payload]
        resp.__enter__ = lambda s: s
        resp.__exit__ = lambda s, *a: False
        return resp

    url = "https://github.com/techwithhussain/Auto-poster/releases/download/v1.1.0/AutoPosterPro_Setup.exe"
    with patch("src.updater.requests.get", side_effect=fake_get), patch("src.updater.subprocess.Popen") as popen:
        ok, msg = apply_installer_update(url, tmp_path, expected_sha256="0" * 64)
    assert not ok and "checksum" in msg.lower()
    popen.assert_not_called()  # a tampered installer is never executed


def test_installer_update_blocks_untrusted_host(tmp_path):
    ok, msg = apply_installer_update("https://evil.example.com/Setup.exe", tmp_path, expected_sha256="x")
    assert not ok and "untrusted" in msg.lower()


def test_sha256_helper(tmp_path):
    f = tmp_path / "f.bin"
    f.write_bytes(b"hello")
    assert _sha256_of_file(f) == hashlib.sha256(b"hello").hexdigest()
