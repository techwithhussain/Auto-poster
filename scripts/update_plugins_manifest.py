"""Generate plugins_manifest.json with SHA-256 hashes for all site plugins."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.plugin_sync import PROTECTED_PLUGIN_FILES, sha256_file

RAW_BASE = "https://raw.githubusercontent.com/techwithhussain/Auto-poster-releases/main/site_plugins"


def main() -> None:
    plugins_dir = ROOT / "src" / "site_plugins"
    manifest_path = ROOT / "plugins_manifest.json"

    existing_removed: list[str] = []
    if manifest_path.is_file():
        try:
            old = json.loads(manifest_path.read_text(encoding="utf-8"))
            existing_removed = [str(k) for k in old.get("removed_keys", []) if k]
        except Exception:
            pass

    plugins: dict[str, dict[str, str]] = {}
    for py_file in sorted(plugins_dir.glob("*.py")):
        if py_file.name in PROTECTED_PLUGIN_FILES:
            continue
        text = py_file.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r'key\s*=\s*["\']([^"\']+)["\']', text)
        site_key = m.group(1) if m else py_file.stem
        plugins[py_file.name] = {
            "key": site_key,
            "sha256": sha256_file(py_file),
            "url": f"{RAW_BASE}/{py_file.name}",
        }

    manifest = {
        "manifest_version": 1,
        "removed_keys": existing_removed,
        "plugins": plugins,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {manifest_path} with {len(plugins)} plugins.")


if __name__ == "__main__":
    main()

