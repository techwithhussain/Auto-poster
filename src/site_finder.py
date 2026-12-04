"""Google Past Hour active website extractor via Chrome CDP."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import parse_qs, quote_plus, urlparse

import requests


@dataclass(frozen=True)
class FoundSite:
    """A website/thread discovered from Google search results."""

    title: str
    url: str
    domain: str
    platform_hint: str
    is_postable: bool = False
    date: str = ""


def search_google_serper(
    keyword: str,
    api_key: str,
    time_label: str = "Past Hour",
    postable_only: bool = False,
    gl: str = "in",
    num: int = 20,
) -> list[FoundSite]:
    """Fetch real Google Search results via Serper.dev API (2,500 free searches)."""
    kw = keyword.strip()
    key = api_key.strip()
    if not kw:
        raise ValueError("Keyword is required.")
    if not key:
        raise ValueError("Serper.dev API Key is required. Get a free key at serper.dev.")

    qdr = TIME_FILTERS.get(time_label, "h")
    payload = {
        "q": kw,
        "gl": gl,
        "hl": "en",
        "tbs": f"qdr:{qdr}",
        "num": num,
    }
    resp = requests.post(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": key, "Content-Type": "application/json"},
        json=payload,
        timeout=15,
    )
    if resp.status_code in (401, 403):
        raise RuntimeError("Invalid Serper.dev API key. Please check your key.")
    resp.raise_for_status()
    data = resp.json()

    raw_items = data.get("organic", [])

    def _resolve_serper_item(item):
        link = (item.get("link") or "").strip()
        displayed = (item.get("displayedLink") or "").strip()
        if "google." in link and ("/goto?" in link or "/url?" in link):
            link = _resolve_google_redirect(link, cite=displayed)
        return item, link

    if any("google." in (it.get("link") or "") for it in raw_items):
        with ThreadPoolExecutor(max_workers=8) as pool:
            resolved_items = list(pool.map(_resolve_serper_item, raw_items))
    else:
        resolved_items = [(it, (it.get("link") or "").strip()) for it in raw_items]

    results: list[FoundSite] = []
    seen: set[str] = set()
    for item, link in resolved_items:
        if not link.startswith("http") or "google.com/" in link or link in seen:
            continue
        seen.add(link)
        domain = urlparse(link).netloc.replace("www.", "")
        results.append(
            FoundSite(
                title=(item.get("title") or domain).strip()[:90],
                url=link,
                domain=domain,
                platform_hint=detect_platform_hint(link),
                is_postable=is_site_postable(link),
                date=(item.get("date") or "").strip(),
            )
        )
    return filter_and_rank_sites(results, postable_only=postable_only)


TIME_FILTERS = {
    "Past Hour": "h",
    "Past 24 Hours": "d",
    "Past Week": "w",
}


def build_google_search_url(keyword: str, time_label: str = "Past Hour", forums_only: bool = False) -> str:
    """Build a clean Google Search URL with time filter (and udm=18 Forums tab when forums_only=True)."""
    q = quote_plus(keyword.strip())
    qdr = TIME_FILTERS.get(time_label, "h")
    if forums_only:
        return f"https://www.google.com/search?q={q}&udm=18&tbs=qdr:{qdr}"
    return f"https://www.google.com/search?q={q}&tbs=qdr:{qdr}"


NON_POSTABLE_DOMAINS = {
    "delta.com",
    "aa.com",
    "united.com",
    "airindia.com",
    "etihad.com",
    "virginaustralia.com",
    "qatarairways.com",
    "emirates.com",
    "lufthansa.com",
    "britishairways.com",
    "southwest.com",
    "alaskaair.com",
    "ryanair.com",
    "flybreeze.com",
    "allegiantair.com",
    "airniugini.com.pg",
    "ana.co.jp",
    "flightaware.com",
    "flightradar24.com",
    "flightstats.com",
    "goibibo.com",
    "makemytrip.com",
    "expedia.com",
    "kayak.com",
    "skyscanner.com",
    "traveloka.com",
    "mensjournal.com",
    "forbes.com",
    "cnn.com",
    "bbc.com",
    "reuters.com",
    "wikipedia.org",
}


def detect_platform_hint(url: str) -> str:
    """Guess forum/CMS platform from URL structure."""
    low = url.lower()
    if "odoo.com/forum" in low or ("/forum/" in low and "/ask" in low):
        return "Odoo Forum"
    if "post-thread" in low or "/forums/" in low:
        return "XenForo / Forum"
    if "/thread/" in low or "proboards" in low or "freeforums.net" in low or "forumotion" in low:
        return "ProBoards / Forum"
    if "/thread/create" in low or "/forum" in low or "/community" in low or "/discussions" in low:
        return "Forum Thread"
    if "quizlet.com" in low:
        return "Quizlet"
    if any(d in low for d in ("scribd.com", "slideshare.net", "issuu.com", "calameo.com", "academia.edu", "archive.org")):
        return "PDF / Doc Share"
    if "goodreads.com" in low:
        return "Goodreads"
    if any(d in low for d in ("reddit.com", "quora.com", "stackexchange.com", "stackoverflow.com")):
        return "Q&A / Community"
    if any(d in low for d in ("medium.com", "substack.com", "blogspot.com", "sites.google.com", "padlet.com", "wakelet.com")):
        return "Blog / UGC"
    if "/wp-" in low or "wordpress" in low:
        return "WordPress"
    return "Website"


def is_site_postable(url: str) -> bool:
    """Return True if the URL looks like a user-postable forum, PDF share, or UGC site."""
    hint = detect_platform_hint(url)
    return hint != "Website"


def filter_and_rank_sites(sites: list[FoundSite], postable_only: bool = True) -> list[FoundSite]:
    """Filter out obvious read-only airline/news sites (when postable_only) and rank postable sites first."""
    filtered = sites
    if postable_only:
        filtered = [
            s for s in sites
            if not s.domain.startswith("flights.")
            and not any(s.domain == d or s.domain.endswith("." + d) for d in NON_POSTABLE_DOMAINS)
        ]
    return sorted(filtered, key=lambda s: (not s.is_postable, s.domain))


def _cite_to_fallback_url(cite: str) -> str:
    """Reconstruct a best-effort URL from Google's <cite> breadcrumb text."""
    text = (cite or "").strip()
    if not text.startswith("http"):
        return ""
    parts = [p.strip() for p in text.split("›") if p.strip()]
    if not parts:
        return ""
    url = parts[0].rstrip("/")
    if len(parts) > 1:
        tail = "/".join(p.strip("/") for p in parts[1:] if p and p != "...")
        if tail:
            url = f"{url}/{tail}"
    return url.rstrip(".")


def _resolve_google_redirect(href: str, cite: str = "") -> str:
    """Resolve Google /goto?url=... or /url?q=... redirect wrappers to the real URL."""
    parsed = urlparse(href)
    if "google." in parsed.netloc and parsed.path == "/url":
        qs = parse_qs(parsed.query)
        for key in ("q", "url"):
            val = (qs.get(key) or [""])[0]
            if val.startswith("http"):
                return val

    if "google." in parsed.netloc and parsed.path == "/goto":
        try:
            resp = requests.get(href, allow_redirects=False, timeout=4)
            loc = resp.headers.get("Location", "")
            if loc.startswith("http"):
                return loc
        except Exception:
            pass
        fallback = _cite_to_fallback_url(cite)
        if fallback:
            return fallback
    return href


def extract_google_results_from_page(page) -> tuple[bool, list[FoundSite]]:
    """Extract clean result URLs from a Google search page.

    Returns (blocked_by_captcha, results).
    """
    try:
        body_text = page.inner_text("body").lower()
    except Exception:
        body_text = ""

    if (
        "unusual traffic" in body_text
        or "sorry/index" in page.url.lower()
        or "i'm not a robot" in body_text
    ):
        return True, []

    raw_items = page.evaluate("""() => {
        const out = [];
        const seen = new Set();
        const headings = Array.from(document.querySelectorAll("h3"));
        for (const h3 of headings) {
            const a = h3.closest("a[href]") || (h3.parentElement ? h3.parentElement.closest("a[href]") : null);
            if (!a) continue;
            const href = a.href || "";
            if (!href.startsWith("http")) continue;
            if (href.includes("googleusercontent.com") || href.includes("gstatic.com")) continue;
            if (href.includes("google.com/") && !href.includes("google.com/goto?") && !href.includes("google.com/url?")) continue;
            if (seen.has(href)) continue;
            const title = (h3.innerText || "").trim();
            if (!title || title.length < 3) continue;
            const card = h3.closest("div.g, div[data-sokoban-container], div.MjjYud") || h3.parentElement?.parentElement?.parentElement;
            const cite = card ? (card.querySelector("cite")?.innerText || "") : "";
            seen.add(href);
            out.push([title.slice(0, 90), href, cite]);
        }
        return out;
    }""")

    def _resolve_item(item):
        title, href, cite = item
        return title, _resolve_google_redirect(href, cite)

    resolved: list[tuple[str, str]]
    if any("google." in it[1] for it in raw_items):
        with ThreadPoolExecutor(max_workers=8) as pool:
            resolved = list(pool.map(_resolve_item, raw_items))
    else:
        resolved = [(it[0], it[1]) for it in raw_items]

    results: list[FoundSite] = []
    seen_urls: set[str] = set()
    for title, url in resolved:
        if not url.startswith("http") or "google.com/" in url or url in seen_urls:
            continue
        seen_urls.add(url)
        domain = urlparse(url).netloc.replace("www.", "")
        results.append(
            FoundSite(
                title=title,
                url=url,
                domain=domain,
                platform_hint=detect_platform_hint(url),
                is_postable=is_site_postable(url),
            )
        )
    return False, results
