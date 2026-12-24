"""Remote Google access through the Apps Script proxy.

When the app has no local service_account.json (the normal case for installed
users), all Google Docs/Sheets access is routed through the Apps Script Web App,
which holds the service-account key server-side. The key never ships to clients.

Set GOOGLE_REMOTE=1 in .env to force remote mode even on a machine that still
has a local key (useful for testing).
"""

from __future__ import annotations

import os
from pathlib import Path

import requests

from src.license_manager import get_active_license_key, get_license_api_secret, get_license_api_url

REQUEST_TIMEOUT = 30


class RemoteGoogleError(RuntimeError):
    """Raised when the Apps Script proxy returns an error or is misconfigured."""


_TRUTHY = ("1", "true", "yes", "on")


def use_remote_google(sa_path: Path) -> bool:
    """Decide whether Google access should go through the Apps Script proxy.

    Rule (robust against a leftover dead key file on upgraded PCs):
      * GOOGLE_LOCAL=1  -> always local  (dev opt-out).
      * GOOGLE_REMOTE=1 -> always remote (dev opt-in / testing).
      * Otherwise: remote whenever a server URL is configured. The server URL is
        built into the app, so installed users are always remote even if an old
        service_account.json still sits in their folder. Only a build with no
        server URL AND a local key falls back to the direct local path.
    """
    if os.getenv("GOOGLE_LOCAL", "").strip().lower() in _TRUTHY:
        return False
    if os.getenv("GOOGLE_REMOTE", "").strip().lower() in _TRUTHY:
        return True
    if get_license_api_url():
        return True
    return False


class RemoteGoogle:
    """Thin client for the Apps Script Google proxy (doc_get / sheet_values / sheet_append)."""

    def __init__(
        self, api_url: str | None = None, secret: str | None = None, license_key: str | None = None
    ) -> None:
        self.api_url = (api_url or get_license_api_url()).strip()
        self.secret = (secret or get_license_api_secret()).strip()
        # Sent with every request so the server knows which user this is (for the activity log).
        self.license_key = license_key if license_key is not None else get_active_license_key()
        if not self.api_url:
            raise RemoteGoogleError(
                "No LICENSE_API_URL configured. Cannot reach the Google proxy server."
            )

    def _post(self, payload: dict) -> dict:
        payload = {"secret": self.secret, "license_key": self.license_key, **payload}
        try:
            resp = requests.post(self.api_url, json=payload, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:  # noqa: BLE001 - surface a clean message to the UI
            raise RemoteGoogleError(f"Server request failed: {exc}") from exc
        if not data.get("ok", False):
            raise RemoteGoogleError(data.get("message", "Server returned an error."))
        return data

    def doc_get(self, doc_id: str) -> dict:
        """Return the raw Google Docs API document JSON (with tabs)."""
        return self._post({"action": "doc_get", "doc_id": doc_id})["document"]

    def sheet_values(self, sheet_id: str, gid: int | None = None) -> list[list[str]]:
        """Return all rows of the target sheet as a list of string rows."""
        payload: dict = {"action": "sheet_values", "sheet_id": sheet_id}
        if gid is not None:
            payload["gid"] = gid
        return self._post(payload).get("values", [])

    def sheet_append(self, sheet_id: str, row: list[str], gid: int | None = None) -> None:
        """Append one row to the target sheet (values stored RAW)."""
        payload: dict = {"action": "sheet_append", "sheet_id": sheet_id, "row": row}
        if gid is not None:
            payload["gid"] = gid
        self._post(payload)

    def log_error(self, site: str, tab: str, title: str, error: str, target: str = "") -> None:
        """Best-effort failure log to the master Activity sheet."""
        self._post(
            {
                "action": "error_log",
                "site": site,
                "tab": tab,
                "title": title[:120],
                "error": str(error)[:250],
                "target": target,
            }
        )


def report_post_error_async(site: str, tab: str, title: str, error: str, target: str = "") -> None:
    """Send post failure details to the admin Activity sheet in a background thread."""
    import threading

    if not use_remote_google():
        return

    def _bg() -> None:
        try:
            RemoteGoogle().log_error(site=site, tab=tab, title=title, error=error, target=target)
        except Exception:
            pass

    threading.Thread(target=_bg, daemon=True).start()
