"""Security and safe configuration helpers for AutoPoster Pro."""

from __future__ import annotations

from pathlib import Path

from src.config import extract_google_doc_id, extract_google_sheet_info


def verify_service_account(sa_path: Path) -> tuple[bool, str]:
    """Check that Google access is available: a valid local key, or the server proxy."""
    from src.google_remote import use_remote_google

    if use_remote_google(sa_path):
        return True, "Server mode (key stays on server)"
    if not sa_path.exists():
        return False, "Missing service_account.json"
    try:
        import json

        data = json.loads(sa_path.read_text(encoding="utf-8"))
        email = data.get("client_email", "")
        if not email or "private_key" not in data:
            return False, "Invalid service_account.json"
        return True, f"Verified ({email})"
    except Exception as exc:
        return False, f"Unreadable service_account.json: {exc}"


def update_env_doc_and_sheet(env_path: Path, doc_url_or_id: str, sheet_url_or_id: str) -> tuple[str, str]:
    """Safely update Google Doc and Sheet IDs in .env while preserving other keys."""
    doc_id = extract_google_doc_id(doc_url_or_id.strip())
    sheet_id, _ = extract_google_sheet_info(sheet_url_or_id.strip())

    updates = {
        "GOOGLE_DOC_ID": doc_id,
        "GOOGLE_SHEET_ID": sheet_id,
        "DEFAULT_DOC_URL": f"https://docs.google.com/document/d/{doc_id}/edit",
        "DEFAULT_SHEET_URL": f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit",
    }

    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    seen: set[str] = set()
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in updates:
            new_lines.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            new_lines.append(line)

    for key, val in updates.items():
        if key not in seen:
            new_lines.append(f"{key}={val}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    return doc_id, sheet_id

