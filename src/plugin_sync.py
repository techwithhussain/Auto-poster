"""SHA-256 verified instant plugin hot-sync for AutoPoster Pro."""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

import requests

DEFAULT_PLUGINS_MANIFEST_URL = (
    "https://raw.githubusercontent.com/techwithhussain/Auto-poster-releases/main/plugins_manifest.json"
)
ALLOWED_RAW_PREFIX = "https://raw.githubusercontent.com/techwithhussain/Auto-poster-releases/"
PROTECTED_PLUGIN_FILES = {"__init__.py", "custom_recipe.py"}


@dataclass
class PluginSyncResult:
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    removed_keys: list[str] = field(default_factory=list)
    error: str = ""

    @property
    def changed(self) -> bool:
        return bool(self.updated or self.removed or self.removed_keys)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def load_local_manifest(ext_dir: Path) -> dict:
    manifest_file = ext_dir / "plugins_manifest.json"
    if not manifest_file.is_file():
        return {}
    try:
        data = json.loads(manifest_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def is_valid_external_plugin(py_file: Path, manifest: dict) -> bool:
    """Verify an external plugin .py file against plugins_manifest.json SHA-256."""
    if py_file.name in PROTECTED_PLUGIN_FILES:
        return False
    plugins_map = manifest.get("plugins")
    if not isinstance(plugins_map, dict):
        return False
    meta = plugins_map.get(py_file.name)
    if not isinstance(meta, dict):
        return False
    expected = str(meta.get("sha256", "")).strip().lower()
    if len(expected) != 64:
        return False
    try:
        return sha256_file(py_file) == expected
    except Exception:
        return False


def sync_plugins(
    root: Path,
    manifest_url: str = DEFAULT_PLUGINS_MANIFEST_URL,
    *,
    force: bool = False,
) -> PluginSyncResult:
    """Fetch plugins_manifest.json and sync SHA-256 verified site plugins.

    In dev mode (not frozen), skips modifying the repo's `src/site_plugins` unless `force=True`.
    """
    result = PluginSyncResult()
    if not force and not getattr(sys, "frozen", False):
        return result

    if not manifest_url.startswith(ALLOWED_RAW_PREFIX):
        result.error = "Blocked untrusted plugin manifest URL."
        return result

    try:
        resp = requests.get(
            manifest_url,
            headers={"Accept": "application/json", "Cache-Control": "no-cache"},
            timeout=8,
        )
        resp.raise_for_status()
        manifest = resp.json()
    except Exception as exc:
        result.error = f"Plugin sync skipped: {exc}"
        return result

    plugins_map = manifest.get("plugins")
    if not isinstance(plugins_map, dict):
        result.error = "Invalid plugins_manifest.json format."
        return result

    ext_dir = root / "src" / "site_plugins"
    ext_dir.mkdir(parents=True, exist_ok=True)

    removed_keys = [str(k) for k in manifest.get("removed_keys", []) if k]
    result.removed_keys = removed_keys

    # Save verified manifest locally so _load_external_plugins enforces SHA-256 on startup
    (ext_dir / "plugins_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )

    # Remove any external .py files that are no longer in the official manifest (or tampered)
    for existing in list(ext_dir.glob("*.py")):
        if existing.name in PROTECTED_PLUGIN_FILES:
            continue
        if existing.name not in plugins_map:
            try:
                existing.unlink()
                result.removed.append(existing.name)
            except Exception:
                pass

    # Download & SHA-256 verify new or updated plugins
    for filename, meta in plugins_map.items():
        if not isinstance(meta, dict) or filename in PROTECTED_PLUGIN_FILES:
            continue
        if not filename.endswith(".py") or "/" in filename or "\\" in filename:
            continue
        expected_sha = str(meta.get("sha256", "")).strip().lower()
        url = str(meta.get("url", "")).strip()
        if len(expected_sha) != 64 or not url.startswith(ALLOWED_RAW_PREFIX):
            result.rejected.append(filename)
            continue

        dest = ext_dir / filename
        if dest.is_file():
            try:
                if sha256_file(dest) == expected_sha:
                    continue
            except Exception:
                pass

        try:
            dl = requests.get(url, headers={"Cache-Control": "no-cache"}, timeout=10)
            dl.raise_for_status()
            content = dl.content
        except Exception:
            continue

        if sha256_bytes(content) != expected_sha:
            result.rejected.append(filename)
            if dest.is_file():
                try:
                    dest.unlink()
                except Exception:
                    pass
            continue

        dest.write_bytes(content)
        result.updated.append(filename)

    return result

