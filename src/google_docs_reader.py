"""Read post items from Google Docs tabs or local JSON/CSV files."""

from __future__ import annotations

import csv
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build

from src.config import PostItem, extract_google_doc_id

DOCS_SCOPES = ["https://www.googleapis.com/auth/documents.readonly"]

_TITLE_PREFIX = re.compile(r"^\s*title\s*:\s*(.+)$", re.IGNORECASE)
_BODY_HEADER = re.compile(r"^\s*(?:content|description|body)\s*:\s*(.*)$", re.IGNORECASE)
_TAGS_PREFIX = re.compile(r"^\s*tags?\s*:\s*(.+)$", re.IGNORECASE)


def _extract_text_from_structural_elements(elements: list[dict[str, Any]]) -> str:
    """Extract plain text from Google Docs structural elements."""
    chunks: list[str] = []
    for element in elements:
        paragraph = element.get("paragraph")
        if paragraph:
            line_parts = [
                part["textRun"].get("content", "")
                for part in paragraph.get("elements", [])
                if "textRun" in part
            ]
            chunks.append("".join(line_parts))
            continue

        table = element.get("table")
        if table:
            for row in table.get("tableRows", []):
                cells = [
                    _extract_text_from_structural_elements(cell.get("content", [])).strip()
                    for cell in row.get("tableCells", [])
                ]
                chunks.append(" | ".join(c for c in cells if c) + "\n")
    return "".join(chunks)


def parse_post_text(raw_text: str, tab_id: str, tab_name: str) -> PostItem | None:
    """Parse a tab's text into a PostItem.

    Supports either explicit labels:
        Title: My question title
        Description: (or Content:)
        Full body text...
        Tags: odoo, help  (optional)
    Or implicit format where the first non-empty line is the title and the rest is the description.
    """
    lines = [line.rstrip() for line in raw_text.replace("\r\n", "\n").split("\n")]
    non_empty = [line for line in lines if line.strip()]
    if not non_empty:
        return None

    title: str | None = None
    tags: list[str] = []
    body_lines: list[str] = []
    in_body = False

    for line in lines:
        stripped = line.strip()
        if not in_body:
            if not stripped:
                continue
            title_match = _TITLE_PREFIX.match(line)
            if title_match and title is None:
                title = title_match.group(1).strip()
                continue
            tags_match = _TAGS_PREFIX.match(line)
            if tags_match:
                tags.extend(t.strip() for t in tags_match.group(1).split(",") if t.strip())
                continue
            body_match = _BODY_HEADER.match(line)
            if body_match:
                in_body = True
                inline_body = body_match.group(1).strip()
                if inline_body:
                    body_lines.append(inline_body)
                continue
            if title is None:
                title = stripped
            else:
                in_body = True
                body_lines.append(line)
        else:
            tags_match = _TAGS_PREFIX.match(line)
            if tags_match and not body_lines:
                tags.extend(t.strip() for t in tags_match.group(1).split(",") if t.strip())
                continue
            body_lines.append(line)

    description = "\n".join(body_lines).strip()
    if not title:
        title = tab_name.strip()
    if not description:
        return None

    return PostItem(
        tab_id=tab_id,
        tab_name=tab_name,
        title=title,
        description=description,
        tags=tags,
    )


def _flatten_tabs(tabs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flatten nested Google Docs tabs while preserving document order."""
    ordered: list[dict[str, Any]] = []
    for tab in tabs:
        ordered.append(tab)
        child_tabs = tab.get("childTabs", [])
        if child_tabs:
            ordered.extend(_flatten_tabs(child_tabs))
    return ordered


def parse_document_tabs(document: dict[str, Any]) -> list[PostItem]:
    """Parse a Google Docs API response (with includeTabsContent=True) into PostItems."""
    tabs = document.get("tabs", [])
    items: list[PostItem] = []

    if tabs:
        for index, tab in enumerate(_flatten_tabs(tabs), start=1):
            props = tab.get("tabProperties", {})
            tab_id = props.get("tabId", f"tab-{index}")
            tab_name = props.get("title", f"Tab {index}")
            body = tab.get("documentTab", {}).get("body", {})
            raw_text = _extract_text_from_structural_elements(body.get("content", []))
            parsed = parse_post_text(raw_text, tab_id=tab_id, tab_name=tab_name)
            if parsed:
                items.append(parsed)
        return items

    # Fallback for older single-body documents without tabs
    body = document.get("body", {})
    raw_text = _extract_text_from_structural_elements(body.get("content", []))
    parsed = parse_post_text(
        raw_text,
        tab_id="main",
        tab_name=document.get("title", "Document"),
    )
    return [parsed] if parsed else []


def load_posts_from_google_doc(doc_url_or_id: str, service_account_file: Path) -> list[PostItem]:
    """Fetch all tabs from a Google Doc using a Service Account JSON file."""
    if not service_account_file.exists():
        raise FileNotFoundError(
            f"Service account JSON not found at {service_account_file}. "
            "See README.md for setup instructions."
        )
    doc_id = extract_google_doc_id(doc_url_or_id)
    creds = Credentials.from_service_account_file(str(service_account_file), scopes=DOCS_SCOPES)
    service = build("docs", "v1", credentials=creds, cache_discovery=False)
    document = service.documents().get(documentId=doc_id, includeTabsContent=True).execute()
    # Every Doc's first tab is "t.0": tag items with the Doc ID so the Sheet can tell Docs apart
    return [replace(item, source_id=f"doc:{doc_id}") for item in parse_document_tabs(document)]


def load_posts_from_google_doc_remote(doc_url_or_id: str, remote=None) -> list[PostItem]:
    """Fetch all tabs from a Google Doc through the Apps Script proxy (no local key)."""
    from src.google_remote import RemoteGoogle

    remote = remote or RemoteGoogle()
    doc_id = extract_google_doc_id(doc_url_or_id)
    document = remote.doc_get(doc_id)
    return [replace(item, source_id=f"doc:{doc_id}") for item in parse_document_tabs(document)]


def load_google_doc_posts(doc_url_or_id: str, service_account_file: Path) -> list[PostItem]:
    """Load a Doc's posts via the proxy (installed users) or local key (dev)."""
    from src.google_remote import use_remote_google

    if use_remote_google(service_account_file):
        return load_posts_from_google_doc_remote(doc_url_or_id)
    return load_posts_from_google_doc(doc_url_or_id, service_account_file)


def load_posts_from_local_file(input_path: Path) -> list[PostItem]:
    """Load posts from a local .json or .csv file for offline/daily batch runs."""
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    suffix = input_path.suffix.lower()
    if suffix == ".json":
        raw = json.loads(input_path.read_text(encoding="utf-8"))
        return [
            PostItem(
                tab_id=str(row.get("tab_id") or f"item-{idx}"),
                tab_name=str(row.get("tab_name") or f"Item {idx}"),
                title=str(row["title"]).strip(),
                description=str(row["description"]).strip(),
                tags=[str(t).strip() for t in row.get("tags", []) if str(t).strip()],
            )
            for idx, row in enumerate(raw, start=1)
            if row.get("title") and row.get("description")
        ]

    if suffix == ".csv":
        with input_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            items: list[PostItem] = []
            for idx, row in enumerate(reader, start=1):
                title = (row.get("title") or "").strip()
                desc = (row.get("description") or row.get("content") or "").strip()
                if not title or not desc:
                    continue
                tags_raw = row.get("tags") or ""
                items.append(
                    PostItem(
                        tab_id=(row.get("tab_id") or f"csv-{idx}").strip(),
                        tab_name=(row.get("tab_name") or f"Row {idx}").strip(),
                        title=title,
                        description=desc,
                        tags=[t.strip() for t in tags_raw.split(",") if t.strip()],
                    )
                )
            return items

    raise ValueError(f"Unsupported local input format {suffix!r}. Use .json or .csv.")

