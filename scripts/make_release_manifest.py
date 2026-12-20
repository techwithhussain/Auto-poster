"""Stamp version.json for a release: set version, installer URL and the Setup.exe SHA-256.

Run this AFTER you have built dist_installer/AutoPosterPro_Setup.exe, and BEFORE you upload it
to the GitHub Release and push version.json. It computes the installer's checksum and writes it
into version.json so every user's app verifies the download before installing it.

Usage (from the project root):
    python scripts/make_release_manifest.py 1.4.25 "Short notes about this release"
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETUP = ROOT / "dist_installer" / "AutoPosterPro_Setup.exe"
VERSION_JSON = ROOT / "version.json"
REPO = "techwithhussain/Auto-poster"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python scripts/make_release_manifest.py <version> [notes]")
        raise SystemExit(2)

    version = sys.argv[1].strip().lstrip("vV")
    notes = sys.argv[2].strip() if len(sys.argv) > 2 else ""

    if not SETUP.exists():
        print(f"ERROR: {SETUP} not found. Build the installer first (python build_installer.py + Inno Setup).")
        raise SystemExit(1)

    installer_sha = sha256_of(SETUP)
    manifest = json.loads(VERSION_JSON.read_text(encoding="utf-8")) if VERSION_JSON.exists() else {}
    manifest["version"] = version
    manifest["download_url"] = f"https://github.com/{REPO}/archive/refs/heads/main.zip"
    manifest["installer_url"] = f"https://github.com/{REPO}/releases/download/v{version}/AutoPosterPro_Setup.exe"
    manifest["installer_sha256"] = installer_sha
    if notes:
        manifest["notes"] = notes
    # The main.zip hash changes on every commit, so it cannot be pinned reliably; leave it empty.
    manifest["zip_sha256"] = ""

    VERSION_JSON.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print("version.json updated:")
    print(f"  version        : {version}")
    print(f"  installer_url  : {manifest['installer_url']}")
    print(f"  installer_sha256: {installer_sha}")
    print()
    print("Next steps:")
    print("  1. Update AppVersion in AutoPosterPro.iss to match, if you have not already.")
    print(f"  2. Create GitHub Release tag v{version} and upload dist_installer/AutoPosterPro_Setup.exe.")
    print("  3. Commit and push version.json.")


if __name__ == "__main__":
    main()
