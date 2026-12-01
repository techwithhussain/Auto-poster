"""Unit tests for config parsing, Google Docs tab parsing, and local input loading."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.config import extract_google_doc_id, extract_google_sheet_info, load_site_profile
from src.google_docs_reader import load_posts_from_local_file, parse_document_tabs, parse_post_text


def test_extract_google_doc_id() -> None:
    url = "https://docs.google.com/document/d/13BhjMkAt3mCi-E_5ODkbEq5xfA4pgXDfSOxiTtZHBrg/edit?pli=1&tab=t.0"
    assert extract_google_doc_id(url) == "13BhjMkAt3mCi-E_5ODkbEq5xfA4pgXDfSOxiTtZHBrg"
    assert extract_google_doc_id("13BhjMkAt3mCi-E_5ODkbEq5xfA4pgXDfSOxiTtZHBrg") == (
        "13BhjMkAt3mCi-E_5ODkbEq5xfA4pgXDfSOxiTtZHBrg"
    )
    with pytest.raises(ValueError):
        extract_google_doc_id("invalid-short")


def test_extract_google_sheet_info() -> None:
    url = "https://docs.google.com/spreadsheets/d/1SPwnjQ2TcI4qnZl9YZSIN4XwvSs55BxF1-xHw7T3KzY/edit?gid=0"
    sheet_id, gid = extract_google_sheet_info(url)
    assert sheet_id == "1SPwnjQ2TcI4qnZl9YZSIN4XwvSs55BxF1-xHw7T3KzY"
    assert gid == 0


def test_parse_post_text_explicit_labels() -> None:
    raw = """Title: How to configure Odoo warehouse?
Tags: warehouse, inventory
Description:
Step 1: Go to Inventory.
Step 2: Enable multi-step routes.
"""
    item = parse_post_text(raw, tab_id="t.0", tab_name="Tab 1")
    assert item is not None
    assert item.title == "How to configure Odoo warehouse?"
    assert item.tags == ["warehouse", "inventory"]
    assert "Step 1: Go to Inventory." in item.description
    assert "Step 2: Enable multi-step routes." in item.description


def test_parse_post_text_implicit_first_line() -> None:
    raw = """Odoo 17 Invoice Error Fix

When posting an invoice I see a journal error.
Please help check accounting settings.
"""
    item = parse_post_text(raw, tab_id="t.1", tab_name="Tab 2")
    assert item is not None
    assert item.title == "Odoo 17 Invoice Error Fix"
    assert item.description.startswith("When posting an invoice")


def test_parse_document_tabs_with_nested_child_tabs() -> None:
    doc = {
        "tabs": [
            {
                "tabProperties": {"tabId": "t.0", "title": "First"},
                "documentTab": {
                    "body": {
                        "content": [
                            {"paragraph": {"elements": [{"textRun": {"content": "Title: Post One\n"}}]}},
                            {"paragraph": {"elements": [{"textRun": {"content": "Content: Body one.\n"}}]}},
                        ]
                    }
                },
                "childTabs": [
                    {
                        "tabProperties": {"tabId": "t.1", "title": "Nested"},
                        "documentTab": {
                            "body": {
                                "content": [
                                    {"paragraph": {"elements": [{"textRun": {"content": "Post Two\n"}}]}},
                                    {"paragraph": {"elements": [{"textRun": {"content": "Body two.\n"}}]}},
                                ]
                            }
                        },
                    }
                ],
            }
        ]
    }
    items = parse_document_tabs(doc)
    assert [i.tab_id for i in items] == ["t.0", "t.1"]
    assert items[0].title == "Post One"
    assert items[0].description == "Body one."
    assert items[1].title == "Post Two"
    assert items[1].description == "Body two."


def test_load_site_profile_with_overrides(tmp_path: Path) -> None:
    sites_file = tmp_path / "sites.yaml"
    sites_file.write_text(
        """
sites:
  odoo_help:
    name: "Odoo Help"
    login_url: "https://www.odoo.com/web/login"
    ask_url: "https://www.odoo.com/forum/help-1/ask"
""",
        encoding="utf-8",
    )
    profile = load_site_profile(
        "odoo_help",
        sites_file,
        ask_url_override="https://other.example.com/forum/ask",
        email_override="user@example.com",
        password_override="secret",
    )
    assert profile.ask_url == "https://other.example.com/forum/ask"
    assert profile.email == "user@example.com"
    assert profile.password == "secret"
    assert 'input[name="post_name"]' in profile.selectors["title"]


def test_load_posts_from_local_json(tmp_path: Path) -> None:
    json_file = tmp_path / "posts.json"
    json_file.write_text(
        json.dumps([{"title": "Sample Title", "description": "Sample body", "tags": ["help"]}]),
        encoding="utf-8",
    )
    items = load_posts_from_local_file(json_file)
    assert len(items) == 1
    assert items[0].title == "Sample Title"
    assert items[0].tags == ["help"]

