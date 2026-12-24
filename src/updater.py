"""GitHub-based auto-updater for AutoPoster Pro."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import requests

# Configure your GitHub raw manifest URL here or in .env as UPDATE_MANIFEST_URL
# Example: "https://raw.githubusercontent.com/<user>/<repo>/main/version.json"
DEFAULT_UPDATE_MANIFEST_URL = "https://api.github.com/repos/techwithhussain/Auto-poster-releases/contents/version.json"

# Files/folders that must NEVER be overwritten during an update
PROTECTED_PATHS = {
    ".env",
    "service_account.json",
    ".license.json",
    ".venv",
    ".git",
    "screenshots",
    "sessions",
    "custom_sites",
    "generated_pdfs",
}


@dataclass(frozen=True)
class UpdateInfo:
    """Update check result."""

    available: bool
    current_version: str
    latest_version: str
    download_url: str = ""
    installer_url: str = ""
    notes: str = ""
    error: str = ""
    # Optional SHA-256 hashes published in version.json. When present they are enforced before
    # an update is applied, so a tampered download (even from the trusted host) is rejected.
    installer_sha256: str = ""
    zip_sha256: str = ""
    # When true in version.json, the app blocks usage until the user installs this update.
    force_update: bool = False


def _sha256_of_file(path: Path) -> str:
    """Return the lowercase hex SHA-256 of a file, read in chunks."""
    import hashlib

    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_version(ver: str) -> tuple[int, ...]:
    """Parse 'v1.2.3' or '1.2.3' into a comparable integer tuple."""
    cleaned = ver.strip().lstrip("vV")
    parts: list[int] = []
    for token in cleaned.split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


def get_local_version(root: Path) -> str:
    """Read version from version.json or fallback to 1.0.0."""
    vfile = root / "version.json"
    if vfile.exists():
        try:
            data = json.loads(vfile.read_text(encoding="utf-8"))
            return str(data.get("version", "1.0.0")).strip()
        except Exception:
            pass
    return "1.0.0"


def get_manifest_url() -> str:
    return os.getenv("UPDATE_MANIFEST_URL", "").strip() or DEFAULT_UPDATE_MANIFEST_URL.strip()


def check_for_updates(root: Path, manifest_url: str | None = None) -> UpdateInfo:
    """Fetch remote version.json and compare against local version."""
    current = get_local_version(root)
    url = manifest_url if manifest_url is not None else get_manifest_url()
    if not url:
        return UpdateInfo(
            available=False,
            current_version=current,
            latest_version=current,
            error="Update URL not configured yet (set UPDATE_MANIFEST_URL in .env).",
        )

    try:
        headers = {"Accept": "application/vnd.github.raw+json", "Cache-Control": "no-cache"}
        resp = requests.get(url, headers=headers, timeout=10)
        if resp.status_code == 403 and "api.github.com" in url:
            resp = requests.get(
                "https://raw.githubusercontent.com/techwithhussain/Auto-poster-releases/main/version.json",
                headers={"Cache-Control": "no-cache"},
                timeout=10,
            )
        resp.raise_for_status()
        data = resp.json()
        latest = str(data.get("version", current)).strip()
        download_url = str(data.get("download_url", "")).strip()
        installer_url = str(data.get("installer_url", "")).strip()
        notes = str(data.get("notes", "")).strip()
        installer_sha256 = str(data.get("installer_sha256", "")).strip().lower()
        zip_sha256 = str(data.get("zip_sha256", "")).strip().lower()
        force_update = bool(data.get("force_update", False))
        available = parse_version(latest) > parse_version(current)
        return UpdateInfo(
            available=available,
            current_version=current,
            latest_version=latest,
            download_url=download_url,
            installer_url=installer_url,
            notes=notes,
            installer_sha256=installer_sha256,
            zip_sha256=zip_sha256,
            force_update=force_update,
        )
    except Exception as exc:
        return UpdateInfo(
            available=False,
            current_version=current,
            latest_version=current,
            error=f"Update check failed: {exc}",
        )


def apply_update_from_zip(root: Path, download_url: str, expected_sha256: str = "") -> tuple[bool, str]:
    """Download GitHub release/branch zip and update app files safely.

    If expected_sha256 is given, the downloaded zip must match it or the update is aborted.
    """
    if not download_url:
        return False, "No download_url provided in version.json."

    req_before = (root / "requirements.txt").read_text(encoding="utf-8") if (root / "requirements.txt").exists() else ""

    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            zip_file = tmp_path / "update.zip"
            with requests.get(download_url, stream=True, timeout=30) as resp:
                resp.raise_for_status()
                with zip_file.open("wb") as fh:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if chunk:
                            fh.write(chunk)

            if expected_sha256:
                actual = _sha256_of_file(zip_file)
                if actual.lower() != expected_sha256.lower():
                    return False, (
                        "Update blocked: downloaded file does not match the published checksum "
                        "(possible tampering). Nothing was changed."
                    )

            extract_dir = tmp_path / "extracted"
            with zipfile.ZipFile(zip_file, "r") as zf:
                zf.extractall(extract_dir)

            entries = list(extract_dir.iterdir())
            src_root = entries[0] if len(entries) == 1 and entries[0].is_dir() else extract_dir

            updated_count = 0
            for item in src_root.iterdir():
                if item.name in PROTECTED_PATHS:
                    continue
                dest = root / item.name
                if item.is_dir():
                    shutil.copytree(item, dest, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, dest)
                updated_count += 1

        req_after = (root / "requirements.txt").read_text(encoding="utf-8") if (root / "requirements.txt").exists() else ""
        if req_after and req_after != req_before:
            pip_exe = root / ".venv" / "Scripts" / "pip.exe"
            if pip_exe.exists():
                subprocess.run(
                    [str(pip_exe), "install", "-r", str(root / "requirements.txt")],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )

        return True, f"Updated {updated_count} items successfully! Please restart AutoPoster Pro."
    except Exception as exc:
        return False, f"Update failed: {exc}"


def apply_installer_update(installer_url: str, root: Path, expected_sha256: str = "") -> tuple[bool, str]:
    """Download trusted GitHub Release Setup.exe, verify its checksum, and launch silent upgrade.

    If expected_sha256 is given, the Setup.exe must match it before it is run, so a swapped or
    tampered installer is never executed on the user's PC.
    """
    allowed_prefixes = (
        "https://github.com/techwithhussain/",
        "https://objects.githubusercontent.com/",
        "https://release-assets.githubusercontent.com/",
    )
    if not installer_url.startswith(allowed_prefixes):
        return False, "Blocked untrusted installer URL."
    try:
        setup_path = Path(tempfile.gettempdir()) / "AutoPosterPro_Setup_Update.exe"
        with requests.get(installer_url, stream=True, timeout=60, allow_redirects=True) as resp:
            resp.raise_for_status()
            with setup_path.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        fh.write(chunk)

        if expected_sha256:
            actual = _sha256_of_file(setup_path)
            if actual.lower() != expected_sha256.lower():
                try:
                    setup_path.unlink()
                except Exception:
                    pass
                return False, (
                    "Update blocked: the installer does not match the published checksum "
                    "(possible tampering). Nothing was installed."
                )

        subprocess.Popen([str(setup_path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/DIR={root}"])
        os._exit(0)
    except Exception as exc:
        return False, f"Installer update failed: {exc}"


def restart_app() -> None:
    """Restart the current Python GUI process cleanly (dev or frozen .exe)."""
    if getattr(sys, "frozen", False):
        subprocess.Popen([sys.executable, *sys.argv[1:]])
        os._exit(0)
    os.execl(sys.executable, sys.executable, *sys.argv)

