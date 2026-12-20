"""Build AutoPoster Pro compiled .exe + clean external updatable plugins package."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / "dist" / "AutoPoster Pro"


def main() -> None:
    py = sys.executable
    icon = ROOT / "assets" / "logo.ico"

    cmd = [
        py,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        "AutoPoster Pro",
        "--collect-all",
        "customtkinter",
        "--collect-all",
        "playwright",
        "--hidden-import",
        "gspread",
        "--hidden-import",
        "dotenv",
        "--hidden-import",
        "fpdf",
        "--hidden-import",
        "requests",
        "--hidden-import",
        "google.oauth2",
        "--hidden-import",
        "googleapiclient",
        "--hidden-import",
        "src.pdf_generator",
        "--hidden-import",
        "src.recorder",
        "--hidden-import",
        "src.notifier",
        "--hidden-import",
        "src.config",
    ]
    if icon.exists():
        cmd.extend(["--icon", str(icon)])
    cmd.append(str(ROOT / "app.py"))

    print("Building AutoPoster Pro.exe with PyInstaller ...")
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    # Copy external updatable plugins & assets next to AutoPoster Pro.exe
    # (Do NOT create src/__init__.py here so compiled src.* inside _internal is never shadowed!)
    plugins_dst = DIST_DIR / "src" / "site_plugins"
    if plugins_dst.exists():
        shutil.rmtree(plugins_dst)
    shutil.copytree(
        ROOT / "src" / "site_plugins",
        plugins_dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )

    for folder in ("assets",):
        dst = DIST_DIR / folder
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(ROOT / folder, dst)

    for empty_dir in ("custom_sites", "generated_pdfs", "screenshots", "sessions"):
        (DIST_DIR / empty_dir).mkdir(exist_ok=True)

    # NOTE: service_account.json is deliberately NOT bundled. The Google key lives only
    # on the Apps Script server now; shipping it here would expose it in the public installer.
    for fname in ("version.json", "requirements.txt", "README_GUIDE.txt"):
        src_f = ROOT / fname
        if src_f.exists():
            shutil.copy2(src_f, DIST_DIR / fname)

    # Safety net: never let a stray key end up in the customer package.
    stray_key = DIST_DIR / "service_account.json"
    if stray_key.exists():
        stray_key.unlink()

    # Clean customer .env (no personal passwords or private keys)
    env_example = ROOT / ".env.example"
    if env_example.exists():
        shutil.copy2(env_example, DIST_DIR / ".env")
    else:
        (DIST_DIR / ".env").write_text("", encoding="utf-8")

    print(f"✓ Built customer package at: {DIST_DIR}")


if __name__ == "__main__":
    main()

