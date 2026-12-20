"""Configuration loading and URL/ID parsing helpers."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

DEFAULT_ODOO_SELECTORS: dict[str, list[str]] = {
    "login_email": ['input[name="login"]', "#login"],
    "login_password": ['input[name="password"]', "#password"],
    "login_submit": [
        'form.oe_login_form .oe_login_buttons button[type="submit"]',
        'form.oe_login_form button.btn-primary[type="submit"]',
        'button[type="submit"]',
    ],
    "title": ['input[name="post_name"]', 'input[name="name"]'],
    "description": [
        '.odoo-editor-editable[contenteditable="true"]',
        '.note-editable[contenteditable="true"]',
        'div[contenteditable="true"].o_wysiwyg_wrapper',
        'textarea[name="content"]',
        'textarea[name="description"]',
    ],
    "tags_input": ['input.select2-input', 'input[name="tags"]'],
    "submit": [
        'form[action*="/ask"] button[type="submit"]',
        'form.js_website_submit_form button[type="submit"]',
        "button.o_wforum_submit_post",
        'button[type="submit"]:has-text("Post")',
    ],
}


@dataclass(frozen=True)
class SiteProfile:
    """Target site configuration and resolved credentials."""

    key: str
    name: str
    login_url: str
    ask_url: str
    email: str
    password: str
    default_tags: list[str] = field(default_factory=list)
    selectors: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class PostItem:
    """Single post extracted from a Google Doc tab or local input."""

    tab_id: str
    tab_name: str
    title: str
    description: str
    tags: list[str] = field(default_factory=list)
    # Where the item came from (Google Doc ID or local folder). Google gives the first tab of
    # EVERY Doc the id "t.0", so tab_id alone cannot tell two Docs apart in the Sheet.
    source_id: str = ""


def posted_key(item: PostItem) -> str:
    """Value stored in the Sheet's 'Tab ID' column: '<source>|<tab_id>' when the source is known."""
    if item.source_id and item.tab_id:
        return f"{item.source_id}|{item.tab_id}"
    return item.tab_id


@dataclass(frozen=True)
class PostResult:
    """Result of publishing a PostItem."""

    site_key: str
    tab_id: str
    tab_name: str
    title: str
    live_url: str
    status: str


def extract_google_doc_id(url_or_id: str) -> str:
    """Extract a Google Doc ID from a full URL or return a bare ID."""
    value = url_or_id.strip()
    match = re.search(r"/document/d/([a-zA-Z0-9_-]+)", value)
    if match:
        return match.group(1)
    if re.fullmatch(r"[a-zA-Z0-9_-]{20,}", value):
        return value
    raise ValueError(f"Could not extract Google Doc ID from: {url_or_id!r}")


def extract_google_sheet_info(url_or_id: str) -> tuple[str, int | None]:
    """Extract (spreadsheet_id, optional_gid) from a Google Sheets URL or bare ID."""
    value = url_or_id.strip()
    match = re.search(r"/spreadsheets/d/([a-zA-Z0-9_-]+)", value)
    sheet_id = match.group(1) if match else value
    if not re.fullmatch(r"[a-zA-Z0-9_-]{20,}", sheet_id):
        raise ValueError(f"Could not extract Google Sheet ID from: {url_or_id!r}")

    gid_match = re.search(r"[?&#]gid=(\d+)", value)
    gid = int(gid_match.group(1)) if gid_match else None
    return sheet_id, gid


def filter_items_by_range(items: list[PostItem], from_tab: int = 0, to_tab: int = 0) -> list[PostItem]:
    """Slice 1-based tab range [from_tab, to_tab] (0 means unbounded)."""
    if from_tab < 0 or to_tab < 0:
        raise ValueError("Tab numbers must be >= 0")
    if from_tab > 0 and to_tab > 0 and from_tab > to_tab:
        raise ValueError(f"From Tab ({from_tab}) cannot be greater than To Tab ({to_tab})")
    start_idx = max(0, from_tab - 1) if from_tab > 0 else 0
    end_idx = to_tab if to_tab > 0 else len(items)
    return items[start_idx:end_idx]


def _merge_selectors(custom: dict[str, Any] | None) -> dict[str, list[str]]:
    merged = {k: list(v) for k, v in DEFAULT_ODOO_SELECTORS.items()}
    if not custom:
        return merged
    for key, val in custom.items():
        if isinstance(val, list) and val:
            merged[key] = [str(item) for item in val]
        elif isinstance(val, str) and val.strip():
            merged[key] = [val.strip()]
    return merged


def load_site_profile(
    site_key: str,
    sites_path: Path,
    *,
    env_path: Path | None = None,
    login_url_override: str | None = None,
    ask_url_override: str | None = None,
    email_override: str | None = None,
    password_override: str | None = None,
) -> SiteProfile:
    """Load a site profile from sites.yaml and resolve credentials from .env or overrides."""
    if env_path and env_path.exists():
        load_dotenv(env_path, override=False)
    else:
        load_dotenv(override=False)

    raw_sites: dict[str, Any] = {}
    if sites_path.exists():
        loaded = yaml.safe_load(sites_path.read_text(encoding="utf-8")) or {}
        raw_sites = loaded.get("sites", {})

    entry = raw_sites.get(site_key)
    if entry is None:
        if not (login_url_override and ask_url_override):
            available = ", ".join(sorted(raw_sites.keys())) or "(none)"
            raise KeyError(
                f"Site {site_key!r} not found in {sites_path}. "
                f"Available sites: {available}. Or pass --login-url and --ask-url."
            )
        entry = {}

    login_url = (login_url_override or entry.get("login_url") or "").strip()
    ask_url = (ask_url_override or entry.get("ask_url") or "").strip()
    if not login_url or not ask_url:
        raise ValueError(f"Site {site_key!r} must define both login_url and ask_url.")

    email_env = entry.get("email_env", "")
    password_env = entry.get("password_env", "")
    email = (email_override or (os.getenv(email_env, "") if email_env else "")).strip()
    password = password_override or (os.getenv(password_env, "") if password_env else "")

    return SiteProfile(
        key=site_key,
        name=entry.get("name", site_key),
        login_url=login_url,
        ask_url=ask_url,
        email=email,
        password=password,
        default_tags=[str(t) for t in entry.get("default_tags", [])],
        selectors=_merge_selectors(entry.get("selectors")),
    )

