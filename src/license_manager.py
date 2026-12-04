"""License Manager with Google Sheets remote kill-switch and machine-ID binding."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import gspread

from src.config import extract_google_sheet_info

# Set your Master Admin License Sheet ID here (or via LICENSE_SHEET_ID in .env).
# When empty, the app runs in local Dev Mode without blocking startup.
DEFAULT_LICENSE_SHEET_ID = "1qg8H_xlNsScctbJJ8BtAif5YkL483yTlemQErZfQdy4"

LICENSE_HEADERS = ["License Key", "User Name", "Status", "Machine ID", "Expiry Date", "Notes"]


@dataclass(frozen=True)
class LicenseCheckResult:
    """Result of validating a license key against the Master Admin Sheet."""

    valid: bool
    message: str
    user_name: str = ""
    expires_at: str = ""


def get_machine_id() -> str:
    """Return a stable, hashed hardware identifier for this Windows PC."""
    raw = f"{platform.node()}-{uuid.getnode()}-{platform.machine()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16].upper()


def get_license_sheet_id() -> str:
    """Return configured Master License Sheet ID (empty string if not configured)."""
    env_val = os.getenv("LICENSE_SHEET_ID", "").strip()
    raw = env_val or DEFAULT_LICENSE_SHEET_ID.strip()
    if not raw:
        return ""
    sheet_id, _ = extract_google_sheet_info(raw)
    return sheet_id


def load_saved_license_key(license_file: Path) -> str:
    """Read locally cached license key if present."""
    if not license_file.exists():
        return ""
    try:
        data = json.loads(license_file.read_text(encoding="utf-8"))
        return str(data.get("license_key", "")).strip()
    except Exception:
        return ""


def load_cached_license_info(license_file: Path) -> dict[str, str]:
    """Read locally cached license metadata (license_key, user_name, machine_id)."""
    if not license_file.exists():
        return {}
    try:
        data = json.loads(license_file.read_text(encoding="utf-8"))
        return {k: str(v).strip() for k, v in data.items()}
    except Exception:
        return {}


def save_license_key(license_file: Path, license_key: str, user_name: str = "") -> None:
    """Persist license key + machine binding locally for instant startup."""
    license_file.write_text(
        json.dumps(
            {
                "license_key": license_key.strip(),
                "user_name": user_name.strip(),
                "machine_id": get_machine_id(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def clear_saved_license_key(license_file: Path) -> None:
    """Remove locally cached license key."""
    if license_file.exists():
        license_file.unlink()


def verify_license_online(
    license_key: str,
    sa_path: Path,
    sheet_id: str | None = None,
    machine_id: str | None = None,
) -> LicenseCheckResult:
    """Validate `license_key` against the Master Admin Google Sheet.

    Checks:
      - Key exists
      - Status == ACTIVE (anything else like BLOCKED/SUSPENDED denies access)
      - Expiry Date (YYYY-MM-DD) is not in the past (IST)
      - Machine ID matches (or binds current Machine ID if blank)
    """
    key_clean = license_key.strip()
    if not key_clean:
        return LicenseCheckResult(valid=False, message="Please enter a License Key.")

    target_sheet_id = sheet_id if sheet_id is not None else get_license_sheet_id()
    if not target_sheet_id:
        return LicenseCheckResult(valid=True, message="Dev Mode (No License Sheet configured)", user_name="Admin")

    if not sa_path.exists():
        return LicenseCheckResult(valid=False, message="Missing service_account.json — cannot verify license.")

    current_machine = machine_id or get_machine_id()

    try:
        client = gspread.service_account(filename=str(sa_path))
        client.set_timeout(12)
        ws = client.open_by_key(target_sheet_id).sheet1
        rows = ws.get_all_values()
    except Exception as exc:
        return LicenseCheckResult(valid=False, message=f"License server unreachable: {exc}")

    if not rows:
        ws.append_row(LICENSE_HEADERS, value_input_option="USER_ENTERED")
        return LicenseCheckResult(valid=False, message="License Sheet initialized — no keys added yet.")

    for row_idx, row in enumerate(rows[1:], start=2):
        if not row or len(row) < 3:
            continue
        row_key = row[0].strip()
        if row_key != key_clean:
            continue

        user_name = row[1].strip() if len(row) > 1 else "User"
        status = row[2].strip().upper() if len(row) > 2 else ""
        bound_machine = row[3].strip().upper() if len(row) > 3 else ""
        expiry_str = row[4].strip() if len(row) > 4 else ""

        if status != "ACTIVE":
            return LicenseCheckResult(
                valid=False,
                message=f"License is {status or 'INACTIVE'}. Contact Admin.",
                user_name=user_name,
            )

        if expiry_str:
            try:
                ist = timezone(timedelta(hours=5, minutes=30))
                today_ist = datetime.now(ist).date()
                exp_date = datetime.strptime(expiry_str, "%Y-%m-%d").date()
                if today_ist > exp_date:
                    return LicenseCheckResult(
                        valid=False,
                        message=f"License expired on {expiry_str}. Contact Admin.",
                        user_name=user_name,
                        expires_at=expiry_str,
                    )
            except ValueError:
                pass

        if bound_machine and bound_machine != current_machine.upper():
            return LicenseCheckResult(
                valid=False,
                message="License is already bound to another PC.",
                user_name=user_name,
            )

        if not bound_machine:
            try:
                ws.update_cell(row_idx, 4, current_machine)
            except Exception:
                pass

        return LicenseCheckResult(
            valid=True,
            message=f"Active ({user_name})",
            user_name=user_name,
            expires_at=expiry_str,
        )

    return LicenseCheckResult(valid=False, message="Invalid License Key.")

