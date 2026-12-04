"""Instant Index Boost & Google Index Checker (Telegraph Hub + WebSub/Wayback Pings + Serper)."""

from __future__ import annotations

import xml.sax.saxutils as xml_esc
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import gspread
import requests

from src.config import extract_google_sheet_info


def check_url_indexed_serper(url: str, serper_api_key: str) -> bool:
    """Return True if Google has indexed `url` (checked via Serper site: query)."""
    key = serper_api_key.strip()
    if not key:
        raise ValueError("Serper API key is required for index checking.")
    clean = url.strip().split("#")[0]
    resp = requests.post(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": key, "Content-Type": "application/json"},
        json={"q": f"site:{clean}", "num": 3},
        timeout=15,
    )
    resp.raise_for_status()
    organic = resp.json().get("organic", [])
    return len(organic) > 0


def publish_telegraph_hub(
    links: list[tuple[str, str]],
    title: str = "Airline & Travel Resource Directory",
) -> str:
    """Publish a clean Telegraph (telegra.ph) index hub page linking to all live URLs."""
    if not links:
        raise ValueError("No links provided for Telegraph hub.")

    acc_resp = requests.post(
        "https://api.telegra.ph/createAccount",
        data={"short_name": "AutoPosterHub", "author_name": "Resource Directory"},
        timeout=15,
    )
    acc_resp.raise_for_status()
    acc_data = acc_resp.json()
    if not acc_data.get("ok"):
        raise RuntimeError(f"Telegraph createAccount failed: {acc_data}")
    token = acc_data["result"]["access_token"]

    nodes: list[dict] = [
        {"tag": "p", "children": ["Curated travel & airline policy reference links:"]}
    ]
    for idx, (link_title, link_url) in enumerate(links[:50], start=1):
        label = (link_title or link_url).strip()[:120]
        nodes.append(
            {
                "tag": "p",
                "children": [
                    f"{idx}. ",
                    {"tag": "a", "attrs": {"href": link_url}, "children": [label]},
                ],
            }
        )

    import json as _json

    page_resp = requests.post(
        "https://api.telegra.ph/createPage",
        data={
            "access_token": token,
            "title": f"{title[:90]} ({datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')})",
            "author_name": "Resource Directory",
            "content": _json.dumps(nodes),
            "return_content": "false",
        },
        timeout=20,
    )
    page_resp.raise_for_status()
    page_data = page_resp.json()
    if not page_data.get("ok"):
        raise RuntimeError(f"Telegraph createPage failed: {page_data}")
    return page_data["result"]["url"]


def ping_url_everywhere(url: str, title: str = "Resource Hub") -> list[str]:
    """Send fast WebSub, Ping-o-Matic, and Wayback crawl triggers for `url`."""
    ok_services: list[str] = []

    # 1. Google PubSubHubbub (WebSub)
    try:
        r1 = requests.post(
            "https://pubsubhubbub.appspot.com/publish",
            data={"hub.mode": "publish", "hub.url": url},
            timeout=8,
        )
        if 200 <= r1.status_code < 400:
            ok_services.append("PubSubHubbub")
    except Exception:
        pass

    # 2. Ping-o-Matic XML-RPC
    try:
        safe_title = xml_esc.escape(title[:80])
        safe_url = xml_esc.escape(url)
        xml_body = (
            '<?xml version="1.0"?>'
            "<methodCall><methodName>weblogUpdates.ping</methodName>"
            f"<params><param><value>{safe_title}</value></param>"
            f"<param><value>{safe_url}</value></param></params></methodCall>"
        )
        r2 = requests.post(
            "http://rpc.pingomatic.com/",
            data=xml_body.encode("utf-8"),
            headers={"Content-Type": "text/xml"},
            timeout=8,
        )
        if 200 <= r2.status_code < 400:
            ok_services.append("Ping-o-Matic")
    except Exception:
        pass

    # 3. Wayback Machine Save (triggers immediate external crawl)
    try:
        r3 = requests.get(
            f"https://web.archive.org/save/{url}",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10,
            allow_redirects=True,
        )
        if 200 <= r3.status_code < 400:
            ok_services.append("Wayback-Crawl")
    except Exception:
        pass

    return ok_services


def run_sheet_index_boost(
    sheet_url_or_id: str,
    sa_path: Path,
    serper_api_key: str,
    check_index_first: bool,
    log: Callable[[str], None],
    stop_event=None,
) -> tuple[int, int, str]:
    """Check Google index status (optional) and boost unindexed Sheet URLs via Telegraph + Pings.

    Returns (indexed_count, boosted_count, hub_url).
    """
    sheet_id, gid = extract_google_sheet_info(sheet_url_or_id)
    client = gspread.service_account(filename=str(sa_path))
    spreadsheet = client.open_by_key(sheet_id)
    if gid is not None:
        matched = [ws for ws in spreadsheet.worksheets() if ws.id == gid]
        ws = matched[0] if matched else spreadsheet.sheet1
    else:
        ws = spreadsheet.sheet1

    rows = ws.get_all_values()
    if len(rows) <= 1:
        log("ℹ️ Google Sheet has no posted URLs yet.")
        return 0, 0, ""

    ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d %H:%M IST")
    indexed_count = 0
    to_boost: list[tuple[str, str]] = []
    seen_urls: set[str] = set()
    updates: list[dict] = []

    for row_idx, row in enumerate(rows[1:], start=2):
        if stop_event is not None and stop_event.is_set():
            log("⏹ Stopped by user.")
            break
        if len(row) < 6:
            continue
        url = row[5].strip()
        title = row[4].strip() if len(row) > 4 else url
        if not url.startswith(("http://", "https://")) or url in seen_urls:
            continue
        seen_urls.add(url)

        if check_index_first and serper_api_key.strip():
            try:
                is_idx = check_url_indexed_serper(url, serper_api_key)
                if is_idx:
                    indexed_count += 1
                    label = f"INDEXED ({ist_now})"
                    log(f"  ✓ Row {row_idx}: INDEXED -> {url[:65]}")
                else:
                    label = f"NOT INDEXED ({ist_now})"
                    to_boost.append((title, url))
                    log(f"  ⏳ Row {row_idx}: NOT INDEXED -> queuing boost")
                updates.append({"range": f"I{row_idx}", "values": [[label]]})
            except Exception as exc:
                log(f"  [!] Row {row_idx} index check error: {exc}")
                to_boost.append((title, url))
        else:
            to_boost.append((title, url))

    if updates:
        try:
            ws.batch_update(updates)
            log(f"✓ Updated Column I (Index Status) for {len(updates)} row(s) in Sheet.")
        except Exception as exc:
            log(f"[!] Sheet update warning: {exc}")

    if not to_boost:
        log("🎉 All Sheet URLs are already indexed in Google!")
        return indexed_count, 0, ""

    log(f"🚀 Boosting {len(to_boost)} unindexed URL(s) ...")
    hub_url = ""
    try:
        hub_url = publish_telegraph_hub(to_boost)
        log(f"✓ Telegraph Hub Live: {hub_url}")
        hub_pings = ping_url_everywhere(hub_url, title="Resource Directory Hub")
        log(f"✓ Hub pinged: {', '.join(hub_pings) if hub_pings else 'completed'}")
    except Exception as exc:
        log(f"ℹ️ Telegraph hub skipped ({type(exc).__name__}) — pinging URLs directly ...")

    pinged_count = 0
    for idx, (t, u) in enumerate(to_boost[:25], start=1):
        if stop_event is not None and stop_event.is_set():
            break
        ok_svcs = ping_url_everywhere(u, title=t or "Resource")
        if ok_svcs:
            pinged_count += 1
        log(f"  ✓ [{idx}/{min(len(to_boost), 25)}] Pinged ({', '.join(ok_svcs) or 'done'}) -> {u[:60]}")

    return indexed_count, pinged_count, hub_url


def boost_custom_urls(
    urls: list[str],
    serper_api_key: str,
    check_index_first: bool,
    log: Callable[[str], None],
    stop_event=None,
) -> tuple[int, int, str]:
    """Check (optional) and boost a user-supplied list of custom URLs."""
    clean_urls: list[str] = []
    seen: set[str] = set()
    for raw in urls:
        u = raw.strip()
        if u.startswith(("http://", "https://")) and u not in seen:
            seen.add(u)
            clean_urls.append(u)

    if not clean_urls:
        raise ValueError("No valid http(s) URLs provided.")

    indexed_count = 0
    to_boost: list[tuple[str, str]] = []
    for idx, u in enumerate(clean_urls, start=1):
        if stop_event is not None and stop_event.is_set():
            log("⏹ Stopped by user.")
            break
        if check_index_first and serper_api_key.strip():
            try:
                if check_url_indexed_serper(u, serper_api_key):
                    indexed_count += 1
                    log(f"  ✓ [{idx}/{len(clean_urls)}] ALREADY INDEXED -> {u[:70]}")
                    continue
                log(f"  ⏳ [{idx}/{len(clean_urls)}] NOT INDEXED -> queuing boost")
            except Exception as exc:
                log(f"  [!] Index check error: {exc}")
        to_boost.append((u, u))

    if not to_boost:
        log("🎉 All entered URLs are already indexed in Google!")
        return indexed_count, 0, ""

    hub_url = ""
    try:
        hub_url = publish_telegraph_hub(to_boost)
        log(f"✓ Telegraph Hub Live: {hub_url}")
        ping_url_everywhere(hub_url, title="Resource Directory Hub")
    except Exception:
        pass

    pinged_count = 0
    for idx, (_t, u) in enumerate(to_boost, start=1):
        if stop_event is not None and stop_event.is_set():
            break
        ok_svcs = ping_url_everywhere(u, title="Resource")
        if ok_svcs:
            pinged_count += 1
        log(f"  ✓ [{idx}/{len(to_boost)}] Boosted ({', '.join(ok_svcs) or 'done'}) -> {u[:70]}")

    return indexed_count, pinged_count, hub_url
