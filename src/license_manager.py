"""License Manager with Google Apps Script API / Google Sheets remote kill-switch, Machine-ID & Per-Site lock."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import gspread
import requests

from src.config import extract_google_sheet_info

# Set your Master Admin License Sheet ID here (or via LICENSE_SHEET_ID in .env).
# When empty (and LICENSE_API_URL is empty), the app runs in local Dev Mode.
DEFAULT_LICENSE_SHEET_ID = "1qg8H_xlNsScctbJJ8BtAif5YkL483yTlemQErZfQdy4"

# Optional Google Apps Script Web App URL (hides the Master Sheet from client PCs).
# Can also be set via LICENSE_API_URL in .env.
DEFAULT_LICENSE_API_URL = (
    "https://script.google.com/macros/s/AKfycbxCTyDIN3KkV7wKx3EyCbpVrrrPVdu2qb_Az-js7Ak40gnKjrTncBRqxbPbugN3czh-_g/exec"
)
DEFAULT_LICENSE_API_SECRET = "AUTOPOSTER_PRO_2026_SECRET"

LICENSE_HEADERS = ["License Key", "User Name", "Status", "Machine ID", "Expiry Date", "Notes", "Allowed Sites"]


def parse_allowed_sites(raw: str | list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """Normalize Allowed Sites cell/payload into a tuple of lowercase site keys or ('ALL',)."""
    if raw is None:
        return ("ALL",)
    if isinstance(raw, (list, tuple)):
        parts = [str(x).strip().lower() for x in raw if str(x).strip()]
    else:
        txt = str(raw).strip()
        if not txt or txt.upper() == "ALL" or txt == "*":
            return ("ALL",)
        parts = [p.strip().lower() for p in txt.split(",") if p.strip()]
    if not parts or any(p in ("all", "*") for p in parts):
        return ("ALL",)
    return tuple(dict.fromkeys(parts))


def is_all_sites_allowed(allowed_sites: tuple[str, ...] | list[str] | None) -> bool:
    """Return True if the license grants access to all sites and custom site tools."""
    if not allowed_sites:
        return True
    return any(str(s).strip().upper() in ("ALL", "*") for s in allowed_sites)


def is_site_allowed(allowed_sites: tuple[str, ...] | list[str] | None, site_key: str) -> bool:
    """Return True if `site_key` is permitted by `allowed_sites`."""
    if is_all_sites_allowed(allowed_sites):
        return True
    key_low = site_key.strip().lower()
    return key_low in {str(s).strip().lower() for s in (allowed_sites or ())}


@dataclass(frozen=True)
class LicenseCheckResult:
    """Result of validating a license key against the License API or Master Admin Sheet."""

    valid: bool
    message: str
    user_name: str = ""
    expires_at: str = ""
    allowed_sites: tuple[str, ...] = ("ALL",)
    notice: str = ""


def get_device_info() -> str:
    """Return a concise PC/OS label for admin visibility in the License Sheet."""
    import getpass

    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    return f"{platform.node()} | {user} | {platform.system()} {platform.release()}"[:120]


def get_running_app_version() -> str:
    """Read local version.json and return 'vX.Y.Z'."""
    import sys

    root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
    vfile = root / "version.json"
    if vfile.is_file():
        try:
            ver = str(json.loads(vfile.read_text(encoding="utf-8")).get("version", "")).strip()
            if ver:
                return f"v{ver}"
        except Exception:
            pass
    return ""


def get_machine_id() -> str:
    """Return a stable, hashed hardware identifier for this Windows PC."""
    raw = f"{platform.node()}-{uuid.getnode()}-{platform.machine()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16].upper()


def get_license_api_url() -> str:
    """Return configured Apps Script License API URL (empty if not configured)."""
    env_val = os.getenv("LICENSE_API_URL", "").strip()
    return env_val or DEFAULT_LICENSE_API_URL.strip()


def get_license_api_secret() -> str:
    """Return the shared secret used to authenticate requests to the Apps Script API."""
    return os.getenv("LICENSE_API_SECRET", "").strip() or DEFAULT_LICENSE_API_SECRET


def get_license_sheet_id() -> str:
    """Return configured Master License Sheet ID (empty string if not configured)."""
    env_val = os.getenv("LICENSE_SHEET_ID", "").strip()
    raw = env_val or DEFAULT_LICENSE_SHEET_ID.strip()
    if not raw:
        return ""
    sheet_id, _ = extract_google_sheet_info(raw)
    return sheet_id


def get_active_license_key() -> str:
    """Return the license key this PC is running on (from the app's .license.json)."""
    if getattr(sys, "frozen", False):
        root = Path(sys.executable).resolve().parent
    else:
        root = Path(__file__).resolve().parent.parent
    return load_saved_license_key(root / ".license.json")


def load_saved_license_key(license_file: Path) -> str:
    """Read locally cached license key if present."""
    if not license_file.exists():
        return ""
    try:
        data = json.loads(license_file.read_text(encoding="utf-8"))
        return str(data.get("license_key", "")).strip()
    except Exception:
        return ""


def load_cached_license_info(license_file: Path) -> dict[str, object]:
    """Read locally cached license metadata (license_key, user_name, machine_id, allowed_sites)."""
    if not license_file.exists():
        return {}
    try:
        data = json.loads(license_file.read_text(encoding="utf-8"))
        out: dict[str, object] = {}
        for k, v in data.items():
            if k == "allowed_sites":
                out[k] = parse_allowed_sites(v)
            else:
                out[k] = str(v).strip()
        return out
    except Exception:
        return {}


def save_license_key(
    license_file: Path,
    license_key: str,
    user_name: str = "",
    allowed_sites: tuple[str, ...] | list[str] = ("ALL",),
) -> None:
    """Persist license key + machine binding + allowed sites locally for instant startup."""
    license_file.write_text(
        json.dumps(
            {
                "license_key": license_key.strip(),
                "user_name": user_name.strip(),
                "machine_id": get_machine_id(),
                "allowed_sites": list(parse_allowed_sites(allowed_sites)),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def clear_saved_license_key(license_file: Path) -> None:
    """Remove locally cached license key."""
    if license_file.exists():
        license_file.unlink()


def _verify_via_apps_script(api_url: str, key_clean: str, current_machine: str) -> LicenseCheckResult:
    secret = get_license_api_secret()
    try:
        resp = requests.post(
            api_url,
            json={
                "secret": secret,
                "license_key": key_clean,
                "machine_id": current_machine,
                "app_version": get_running_app_version(),
                "device_info": get_device_info(),
            },
            timeout=12,
        )
        data = resp.json()
    except Exception as exc:
        return LicenseCheckResult(valid=False, message=f"License server unreachable: {exc}")

    return LicenseCheckResult(
        valid=bool(data.get("valid", False)),
        message=str(data.get("message", "Unknown license response")),
        user_name=str(data.get("user_name", "")),
        expires_at=str(data.get("expires_at", "")),
        allowed_sites=parse_allowed_sites(data.get("allowed_sites")),
        notice=str(data.get("notice", "")).strip(),
    )


def verify_license_online(
    license_key: str,
    sa_path: Path,
    sheet_id: str | None = None,
    machine_id: str | None = None,
    api_url: str | None = None,
) -> LicenseCheckResult:
    """Validate `license_key` against the Apps Script API (if configured) or Master Admin Google Sheet."""
    key_clean = license_key.strip()
    if not key_clean:
        return LicenseCheckResult(valid=False, message="Please enter a License Key.")

    current_machine = machine_id or get_machine_id()

    target_api_url = api_url if api_url is not None else get_license_api_url()
    if target_api_url:
        return _verify_via_apps_script(target_api_url, key_clean, current_machine)

    target_sheet_id = sheet_id if sheet_id is not None else get_license_sheet_id()
    if not target_sheet_id:
        return LicenseCheckResult(valid=True, message="Dev Mode (No License Sheet configured)", user_name="Admin")

    if not sa_path.exists():
        return LicenseCheckResult(valid=False, message="Missing service_account.json — cannot verify license.")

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
        allowed_raw = row[6].strip() if len(row) > 6 else ""
        allowed_sites = parse_allowed_sites(allowed_raw)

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
            allowed_sites=allowed_sites,
        )

    return LicenseCheckResult(valid=False, message="Invalid License Key.")
