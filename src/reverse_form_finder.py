"""Universal Reverse Form Finder — discovers the posting/upload form URL from any live posted URL."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests

HEADERS_BROWSER = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_FORM_URL_KEYWORDS = (
    "form",
    "webform",
    "upload",
    "submit",
    "post-thread",
    "create",
    "register",
    "inscripcion",
    "registro",
    "contacto",
    "contact",
    "apply",
    "add",
    "new",
    "ask",
    "topic",
    "thread",
    "subir",
    "envio",
)


@dataclass(frozen=True)
class UrlClues:
    """Extracted domain, CMS hint, slug keywords, and direct probe URLs from a posted URL."""

    base_url: str
    domain: str
    cms_hint: str
    slug_keywords: str
    probe_urls: tuple[str, ...]


@dataclass(frozen=True)
class FormCandidate:
    """An inspected candidate URL with detected form capabilities."""

    url: str
    source: str
    cms_hint: str
    title: str
    has_form: bool
    has_file_upload: bool
    has_textarea: bool
    has_captcha: bool
    requires_login: bool
    score: int


class _HtmlFormParser(HTMLParser):
    """Lightweight dependency-free HTML parser for forms, inputs, links, and title."""

    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url
        self.in_title = False
        self.title_parts: list[str] = []
        self.forms: list[dict[str, object]] = []
        self._cur_form: dict[str, object] | None = None
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if t == "title":
            self.in_title = True
        elif t == "a":
            href = attr_map.get("href", "").strip()
            if href and not href.startswith(("#", "javascript:", "mailto:", "tel:")):
                self.links.append(urljoin(self.base_url, href))
        elif t == "form":
            action = attr_map.get("action", "").lower()
            cls = attr_map.get("class", "").lower()
            fid = attr_map.get("id", "").lower()
            is_search = any(tok in f"{action} {cls} {fid}" for tok in ("search", "buscar", "newsletter"))
            self._cur_form = {
                "is_search": is_search,
                "file": False,
                "textarea": False,
                "password": False,
                "text_inputs": 0,
            }
        elif t == "input" and self._cur_form is not None:
            itype = attr_map.get("type", "text").lower()
            if itype == "file":
                self._cur_form["file"] = True
            elif itype == "password":
                self._cur_form["password"] = True
            elif itype in ("text", "email", "url", "tel", "number"):
                self._cur_form["text_inputs"] = int(self._cur_form["text_inputs"]) + 1
        elif t == "textarea" and self._cur_form is not None:
            self._cur_form["textarea"] = True

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = False
        elif t == "form" and self._cur_form is not None:
            self.forms.append(self._cur_form)
            self._cur_form = None

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)


def _clean_slug_words(slug: str) -> str:
    words = [w for w in re.split(r"[_\-]+", slug.lower()) if len(w) >= 3 and w not in ("sid", "tmp", "pdf", "doc")]
    return " ".join(words[:5])


def _extract_root_domain(domain: str) -> str:
    """Return registrable-like root domain for common subdomains (e.g. ia600403.us.archive.org -> archive.org)."""
    parts = [p for p in domain.split(".") if p]
    if len(parts) <= 2:
        return domain
    # Handle 2-part ccTLDs like co.uk, com.au, edu.co, org.in
    if len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "net", "edu", "gov", "ac"):
        return ".".join(parts[-3:]) if len(parts) >= 3 else domain
    return ".".join(parts[-2:])


_KNOWN_PLATFORM_UPLOADS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("archive.org", "Internet Archive", ("https://archive.org/upload", "https://archive.org/create/")),
    ("zenodo.org", "Zenodo (PDF Upload)", ("https://zenodo.org/uploads/new",)),
    ("scribd.com", "Scribd (PDF Upload)", ("https://www.scribd.com/upload-document",)),
    ("slideshare.net", "SlideShare (PDF Upload)", ("https://www.slideshare.net/upload",)),
    ("issuu.com", "Issuu (PDF Upload)", ("https://issuu.com/home/publisher",)),
    ("calameo.com", "Calameo (PDF Upload)", ("https://www.calameo.com/publish",)),
    ("studocu.com", "Studocu (Doc Upload)", ("https://www.studocu.com/en-us/upload",)),
    ("academia.edu", "Academia.edu", ("https://www.academia.edu/upload",)),
    ("quizlet.com", "Quizlet (Study Guides)", ("https://quizlet.com/study-guides/upload",)),
)


def extract_url_clues(posted_url: str) -> UrlClues:
    """Analyze any live posted URL (PDF, article, thread) and build likely form probe URLs."""
    clean = posted_url.strip()
    if not clean.startswith(("http://", "https://")):
        clean = "https://" + clean

    parsed = urlparse(clean)
    base_url = f"{parsed.scheme}://{parsed.netloc}"
    domain = parsed.netloc.lower().replace("www.", "")
    root_domain = _extract_root_domain(domain)
    root_base = f"https://{root_domain}"
    path = parsed.path or "/"
    low_path = path.lower()

    probes: list[str] = []
    cms_hint = "Generic Website"
    slug_keywords = ""

    # 0. Known Parasite / Storage Platforms (e.g., ia600403.us.archive.org -> archive.org/upload)
    for plat_dom, plat_name, plat_urls in _KNOWN_PLATFORM_UPLOADS:
        if domain == plat_dom or domain.endswith("." + plat_dom) or root_domain == plat_dom:
            cms_hint = plat_name
            probes.extend(plat_urls)
            domain = plat_dom
            base_url = f"https://{plat_dom}"
            break

    # If file is hosted on a CDN/storage subdomain (cdn.*, files.*, media.*, static.*, ia*.*),
    # also probe the root domain's common upload/form endpoints.
    candidate_bases = [base_url]
    if root_base != base_url:
        candidate_bases.append(root_base)

    # 1. Drupal Webform: /sites/default/files/webform/<form_slug>/...
    m_wf = re.search(r"/webform/([^/]+)/", low_path)
    if m_wf:
        cms_hint = "Drupal Webform"
        raw_slug = m_wf.group(1)
        dashed = raw_slug.replace("_", "-")
        slug_keywords = _clean_slug_words(raw_slug)
        for prefix in ("", "/es", "/en"):
            probes.extend(
                [
                    f"{base_url}{prefix}/form/{dashed}",
                    f"{base_url}{prefix}/webform/{dashed}",
                    f"{base_url}{prefix}/form/{raw_slug}",
                    f"{base_url}{prefix}/webform/{raw_slug}",
                ]
            )
    elif "/sites/default/files/" in low_path:
        cms_hint = "Drupal"
        probes.extend([f"{base_url}/node/add", f"{base_url}/contact", f"{base_url}/forms", f"{base_url}/user/register"])
    elif "/wp-content/uploads/" in low_path:
        cms_hint = "WordPress"
        probes.extend(
            [
                f"{base_url}/submit",
                f"{base_url}/upload",
                f"{base_url}/guest-post",
                f"{base_url}/contact",
                f"{base_url}/wp-login.php?action=register",
            ]
        )
    elif "/attachments/" in low_path or "/post-thread" in low_path or "/threads/" in low_path:
        cms_hint = "Forum (XenForo / phpBB)"
        probes.extend([f"{base_url}/forums/", f"{base_url}/post-thread", f"{base_url}/register"])
    elif "/storage/" in low_path:
        cms_hint = "Laravel / Custom App"
        probes.extend([f"{base_url}/upload", f"{base_url}/submit", f"{base_url}/create"])

    # 2. Parent paths of the posted URL (useful for forums/articles/threads)
    parts = [p for p in path.split("/") if p]
    for i in range(len(parts) - 1, 0, -1):
        sub = "/".join(parts[:i])
        if any(skip in sub.lower() for skip in ("sites/default/files", "wp-content/uploads", "_sid_")):
            continue
        probes.append(f"{base_url}/{sub}")

    # 3. Universal common form/upload endpoints
    for b_url in candidate_bases:
        for suffix in (
            "/form",
            "/forms",
            "/upload",
            "/submit",
            "/create",
            "/post",
            "/new",
            "/register",
            "/contact",
            "/community",
            "/forum",
        ):
            probes.append(f"{b_url}{suffix}")

    if not slug_keywords and parts:
        for seg in reversed(parts[:-1]):
            if seg.lower() not in ("sites", "default", "files", "uploads", "wp-content", "webform", "_sid_"):
                slug_keywords = _clean_slug_words(seg)
                if slug_keywords:
                    break

    deduped = tuple(dict.fromkeys(probes))
    return UrlClues(
        base_url=base_url,
        domain=domain,
        cms_hint=cms_hint,
        slug_keywords=slug_keywords,
        probe_urls=deduped,
    )


def _discover_links_from_home_and_sitemap(base_url: str, domain: str) -> list[tuple[str, str]]:
    """Fetch homepage and sitemap.xml to discover internal form/upload/forum links."""
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    try:
        resp = requests.get(base_url, headers=HEADERS_BROWSER, timeout=7)
        if 200 <= resp.status_code < 400 and "html" in resp.headers.get("content-type", "").lower():
            parser = _HtmlFormParser(base_url)
            parser.feed(resp.text[:250_000])
            for lnk in parser.links:
                low = lnk.lower()
                if domain in urlparse(lnk).netloc.lower() and any(k in low for k in _FORM_URL_KEYWORDS):
                    if lnk not in seen and not low.split("?")[0].endswith(".pdf"):
                        seen.add(lnk)
                        found.append((lnk, "Homepage Link"))
    except Exception:
        pass

    try:
        sm = requests.get(f"{base_url}/sitemap.xml", headers=HEADERS_BROWSER, timeout=6)
        if 200 <= sm.status_code < 400 and "<loc>" in sm.text.lower():
            locs = re.findall(r"<loc>\s*(https?://[^<\s]+)\s*</loc>", sm.text, flags=re.IGNORECASE)
            for lnk in locs[:300]:
                low = lnk.lower()
                if any(k in low for k in _FORM_URL_KEYWORDS) and not low.split("?")[0].endswith(".pdf"):
                    if lnk not in seen:
                        seen.add(lnk)
                        found.append((lnk, "Sitemap"))
    except Exception:
        pass

    return found[:12]


def _search_domain_forms_serper(domain: str, slug_keywords: str, api_key: str) -> list[tuple[str, str]]:
    """Use Serper.dev to find indexed form/upload pages on the target domain."""
    key = api_key.strip()
    if not key:
        return []

    queries = []
    if slug_keywords:
        queries.append(f'site:{domain} "{slug_keywords}"')
    queries.append(
        f"site:{domain} (inurl:form OR inurl:webform OR inurl:upload OR inurl:submit OR inurl:post-thread OR inurl:register)"
    )

    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for q in queries:
        try:
            resp = requests.post(
                "https://google.serper.dev/search",
                headers={"X-API-KEY": key, "Content-Type": "application/json"},
                json={"q": q, "num": 15},
                timeout=12,
            )
            if resp.status_code != 200:
                continue
            for item in resp.json().get("organic", []):
                lnk = (item.get("link") or "").strip()
                if not lnk.startswith("http") or lnk in seen:
                    continue
                if lnk.lower().split("?")[0].endswith(".pdf"):
                    continue
                seen.add(lnk)
                found.append((lnk, "Google site: Search"))
        except Exception:
            continue
    return found[:15]


def inspect_candidate_url(url: str, source: str, cms_hint: str, timeout: float = 10.0) -> FormCandidate | None:
    """Fetch a candidate URL and inspect whether it contains a usable post/upload form."""
    low_url = url.lower()
    if low_url.split("?")[0].endswith((".pdf", ".jpg", ".jpeg", ".png", ".zip", ".docx")):
        return None

    try:
        resp = requests.get(url, headers=HEADERS_BROWSER, allow_redirects=True, timeout=timeout)
    except Exception:
        return None

    if resp.status_code >= 400:
        return None

    ctype = resp.headers.get("content-type", "").lower()
    if ctype and "html" not in ctype and "text" not in ctype:
        return None

    final_url = resp.url or url
    html_text = resp.text[:300_000]
    parser = _HtmlFormParser(final_url)
    try:
        parser.feed(html_text)
    except Exception:
        pass

    usable_forms = [
        f
        for f in parser.forms
        if not f["is_search"] and (f["file"] or f["textarea"] or int(f["text_inputs"]) >= 2)
    ]
    has_form = bool(usable_forms)
    has_file_upload = any(bool(f["file"]) for f in usable_forms)
    has_textarea = any(bool(f["textarea"]) for f in usable_forms)
    requires_login = bool(parser.forms) and all(bool(f["password"]) for f in parser.forms) and not has_file_upload

    low_html = html_text.lower()
    is_challenge = any(tok in low_html for tok in ("client challenge", "just a moment...", "enable javascript and cookies"))
    has_captcha = is_challenge or any(
        tok in low_html
        for tok in ("g-recaptcha", "recaptcha/api", "hcaptcha", "cf-turnstile", "px-captcha", "captcha")
    )

    score = 0
    if has_file_upload:
        score += 50
    if has_form:
        score += 30
    if has_textarea:
        score += 15
    if not is_challenge and any(k in final_url.lower() for k in _FORM_URL_KEYWORDS):
        score += 15
    if source == "Google site: Search":
        score += 10
    if requires_login:
        score -= 20
    if has_captcha:
        score -= 10

    title = " ".join("".join(parser.title_parts).split())[:80] or final_url
    return FormCandidate(
        url=final_url,
        source=source,
        cms_hint=cms_hint,
        title=title,
        has_form=has_form,
        has_file_upload=has_file_upload,
        has_textarea=has_textarea,
        has_captcha=has_captcha,
        requires_login=requires_login,
        score=score,
    )


def find_form_urls_from_post(
    posted_url: str,
    serper_api_key: str = "",
    max_candidates: int = 24,
) -> tuple[UrlClues, list[FormCandidate]]:
    """Discover and verify likely form/upload URLs from any live posted URL."""
    clues = extract_url_clues(posted_url)

    pool_map: dict[str, str] = {}
    for u in clues.probe_urls:
        pool_map.setdefault(u, "CMS / Path Probe")

    for u, src in _discover_links_from_home_and_sitemap(clues.base_url, clues.domain):
        pool_map.setdefault(u, src)

    if serper_api_key.strip():
        for u, src in _search_domain_forms_serper(clues.domain, clues.slug_keywords, serper_api_key):
            pool_map.setdefault(u, src)

    items = list(pool_map.items())[:max_candidates]
    candidates: list[FormCandidate] = []
    seen_final: set[str] = set()

    with ThreadPoolExecutor(max_workers=8) as pool:
        inspected = list(
            pool.map(lambda pair: inspect_candidate_url(pair[0], pair[1], clues.cms_hint), items)
        )

    for cand in inspected:
        if cand is None or cand.url in seen_final:
            continue
        seen_final.add(cand.url)
        is_known_upload = any(
            ku in cand.url.lower()
            for _, _, urls in _KNOWN_PLATFORM_UPLOADS
            for ku in urls
        )
        if cand.has_form or cand.score >= 15 or is_known_upload:
            candidates.append(cand)

    # Surface known platform upload URLs / exact CMS probes / Google site: matches if HTTP probe was login-gated/blocked
    known_urls_for_hint = [
        u for plat_dom, _, urls in _KNOWN_PLATFORM_UPLOADS if clues.domain == plat_dom for u in urls
    ]
    for ku in known_urls_for_hint:
        if ku not in seen_final:
            seen_final.add(ku)
            candidates.append(
                FormCandidate(
                    url=ku,
                    source="Known Platform Upload",
                    cms_hint=clues.cms_hint,
                    title=f"{clues.cms_hint} Official Upload Page (Login may be required)",
                    has_form=True,
                    has_file_upload=True,
                    has_textarea=False,
                    has_captcha=False,
                    requires_login=True,
                    score=60,
                )
            )

    if not candidates:
        for u, src in items:
            low_u = u.lower()
            if low_u.split("?")[0].endswith((".pdf", ".jpg", ".jpeg", ".png", ".zip", ".docx")):
                continue
            is_exact_cms = clues.cms_hint == "Drupal Webform" and ("/form/" in low_u or "/webform/" in low_u)
            if src == "Google site: Search" or is_exact_cms:
                if u not in seen_final:
                    seen_final.add(u)
                    candidates.append(
                        FormCandidate(
                            url=u,
                            source=src,
                            cms_hint=clues.cms_hint,
                            title="⏳ Server slow/protected — click Open or + Teach in Chrome",
                            has_form=False,
                            has_file_upload=is_exact_cms,
                            has_textarea=False,
                            has_captcha=False,
                            requires_login=False,
                            score=8 if is_exact_cms else 5,
                        )
                    )

    candidates.sort(key=lambda c: (-c.score, not c.has_file_upload, not c.has_form, c.url))
    return clues, candidates

