"""AI Smart Form Finder — auto-detect Title, Content, File & Submit fields via Gemini."""

from __future__ import annotations

import json
import re
from typing import Any

import requests

from src.recorder import RecordedStep

_EXTRACT_CANDIDATES_JS = """(isChildFrame) => {
    const out = [];
    const esc = (v) => String(v || "").replace(/\\\\/g, "\\\\\\\\").replace(/'/g, "\\\\'");
    const isVis = (el) => {
        if (!el) return false;
        const st = window.getComputedStyle(el);
        if (st.display === "none" || st.visibility === "hidden" || st.opacity === "0") return false;
        const r = el.getBoundingClientRect();
        return r.width > 4 && r.height > 4;
    };
    const getLabel = (el) => {
        if (el.id) {
            const lbl = document.querySelector(`label[for='${esc(el.id)}']`);
            if (lbl) return (lbl.innerText || "").trim().slice(0, 60);
        }
        const wrap = el.closest("label");
        if (wrap) return (wrap.innerText || "").trim().slice(0, 60);
        const prev = el.previousElementSibling;
        if (prev && prev.innerText) return prev.innerText.trim().slice(0, 60);
        return "";
    };
    const buildSelectors = (el) => {
        const tag = el.tagName.toLowerCase();
        const sels = [];
        if (tag === "body" && isChildFrame) {
            sels.push("body");
            return sels;
        }
        if (el.id && !/^\\d/.test(el.id) && !el.id.includes(":")) {
            sels.push("#" + el.id);
        }
        const name = el.getAttribute("name");
        if (name) sels.push(`${tag}[name='${esc(name)}']`);
        const ph = el.getAttribute("placeholder");
        if (ph) sels.push(`${tag}[placeholder='${esc(ph)}']`);
        const aria = el.getAttribute("aria-label");
        if (aria) sels.push(`${tag}[aria-label='${esc(aria)}']`);
        const type = el.getAttribute("type");
        const val = (el.value || "").trim();
        if (tag === "input" && type === "submit" && val) {
            sels.push(`input[type='submit'][value='${esc(val)}']`);
        }
        if (tag === "input" && type === "file") {
            sels.push("input[type='file']");
        }
        const txt = (el.innerText || "").trim();
        if ((tag === "button" || el.getAttribute("role") === "button") && txt && txt.length <= 40) {
            sels.push(`${tag}:has-text('${esc(txt)}')`);
        }
        if (el.isContentEditable) {
            sels.push(`${tag}[contenteditable='true']`);
        }
        if (sels.length === 0 && type) sels.push(`${tag}[type='${esc(type)}']`);
        return sels;
    };

    if (isChildFrame && document.body && (document.body.isContentEditable || document.designMode === "on")) {
        out.push({
            tag: "body",
            type: "richtext_iframe",
            name: "",
            id: "",
            placeholder: "",
            label: "WYSIWYG Editor Iframe",
            text: (document.body.innerText || "").trim().slice(0, 40),
            is_iframe: true,
            selectors: ["body"],
        });
        return out;
    }

    const nodes = document.querySelectorAll(
        "input:not([type='hidden']), textarea, select, button, [contenteditable='true'], a[role='button']"
    );
    for (const el of nodes) {
        if (!isVis(el) && el.getAttribute("type") !== "file") continue;
        const selectors = buildSelectors(el);
        if (selectors.length === 0) continue;
        const lbl = getLabel(el);
        const req = Boolean(
            el.required ||
            el.getAttribute("aria-required") === "true" ||
            lbl.includes("*")
        );
        out.push({
            tag: el.tagName.toLowerCase(),
            type: (el.getAttribute("type") || (el.isContentEditable ? "contenteditable" : "")).toLowerCase(),
            name: el.getAttribute("name") || "",
            id: el.id || "",
            placeholder: el.getAttribute("placeholder") || "",
            label: lbl,
            text: ((el.innerText || el.value || "") + "").trim().slice(0, 60),
            required: req,
            is_iframe: Boolean(isChildFrame),
            selectors,
        });
        if (out.length >= 45) break;
    }
    return out;
}"""


def extract_form_candidates(page) -> list[dict[str, Any]]:
    """Extract visible interactive form fields & buttons across main page and child iframes."""
    candidates: list[dict[str, Any]] = []
    for idx, frame in enumerate(page.frames):
        try:
            items = frame.evaluate(_EXTRACT_CANDIDATES_JS, idx > 0)
            for it in items:
                it["idx"] = len(candidates)
                candidates.append(it)
                if len(candidates) >= 50:
                    return candidates
        except Exception:
            continue
    return candidates


def detect_page_captcha(page) -> str:
    """Detect if the page has reCAPTCHA, hCaptcha, Turnstile, or a captcha input."""
    try:
        found = page.evaluate("""() => {
            if (document.querySelector("iframe[src*='recaptcha'], .g-recaptcha")) return "reCAPTCHA";
            if (document.querySelector("iframe[src*='hcaptcha'], .h-captcha")) return "hCaptcha";
            if (document.querySelector("iframe[src*='turnstile'], .cf-turnstile")) return "Cloudflare Turnstile";
            if (document.querySelector("input[name*='captcha' i]:not([type='hidden'])")) return "Image/Text CAPTCHA";
            return "";
        }""")
        return str(found or "")
    except Exception:
        return ""


def heuristic_detect_form(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    """Rule-based fallback to identify guest name, title, content, file upload, and submit button."""
    guest_idx = None
    title_idx = None
    content_idx = None
    file_idx = None
    submit_idx = None

    for c in candidates:
        idx = c["idx"]
        blob = f"{c.get('name','')} {c.get('id','')} {c.get('placeholder','')} {c.get('label','')} {c.get('text','')}".lower()
        tag = c.get("tag", "")
        typ = c.get("type", "")

        if typ == "file" and file_idx is None:
            file_idx = idx
            continue

        if (tag == "button" or typ in ("submit", "button")) and submit_idx is None:
            if any(k in blob for k in ("post", "create", "submit", "publish", "save", "send", "ask", "thread")):
                submit_idx = idx
                continue

        if guest_idx is None and tag == "input" and typ in ("text", ""):
            if "guest" in blob:
                guest_idx = idx
                continue

        if title_idx is None and tag == "input" and typ in ("text", "", "search"):
            if any(bad in blob for bad in ("guest", "username", "user_name", "email", "search", "login")):
                continue
            if any(k in blob for k in ("title", "subject", "headline", "topic", "question")):
                title_idx = idx
                continue

        if content_idx is None and (tag == "textarea" or typ in ("contenteditable", "richtext_iframe")):
            content_idx = idx

    mandatory = [
        c.get("label") or c.get("name") or c.get("placeholder") or c["tag"]
        for c in candidates
        if c.get("required")
    ]
    return {
        "guest_idx": guest_idx,
        "title_idx": title_idx,
        "content_idx": content_idx,
        "file_idx": file_idx,
        "submit_idx": submit_idx,
        "mandatory_fields": mandatory[:6],
        "notes": f"Mandatory: {', '.join(mandatory[:4])}" if mandatory else "Heuristic detection",
    }


def click_create_post_link_if_needed(page) -> bool:
    """If current page is a forum board/listing without a form, click 'Create Thread' / 'New Post'."""
    selectors = (
        "a[href*='/thread/new']",
        "a[href*='/post/new']",
        "a:has-text('Create Thread')",
        "a:has-text('New Thread')",
        "a:has-text('New Topic')",
        "a:has-text('New Post')",
        "a:has-text('Ask a Question')",
        "button:has-text('Create Thread')",
        "button:has-text('New Topic')",
    )
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.is_visible():
                loc.click()
                page.wait_for_load_state("domcontentloaded", timeout=15000)
                return True
        except Exception:
            continue
    return False


def detect_form_with_gemini(candidates: list[dict[str, Any]], api_key: str, page_url: str) -> dict[str, Any]:
    """Ask Gemini 2.5 Flash to map real DOM candidate indices to Title, Content, File, Submit."""
    key = api_key.strip()
    if not key:
        raise ValueError("Gemini API key is required.")
    if not candidates:
        raise RuntimeError("No visible form elements found on this page.")

    compact = [
        {
            "idx": c["idx"],
            "tag": c["tag"],
            "type": c["type"],
            "name": c["name"],
            "id": c["id"],
            "placeholder": c["placeholder"],
            "label": c["label"],
            "text": c["text"],
            "is_iframe": c.get("is_iframe", False),
        }
        for c in candidates
    ]

    prompt = (
        f"You are analyzing a web form at URL: {page_url}\n"
        "Identify the exact candidate `idx` for:\n"
        "- `title_idx`: Post/thread title or subject input (null if none)\n"
        "- `content_idx`: Main post body / description textarea, contenteditable, or richtext_iframe (null if none)\n"
        "- `file_idx`: File/PDF upload input[type=file] if present (null if none)\n"
        "- `submit_idx`: Primary Submit / Create Thread / Publish / Post button (null if none)\n"
        "- `notes`: Short 1-line explanation.\n\n"
        "Return ONLY valid JSON with keys: title_idx, content_idx, file_idx, submit_idx, notes.\n"
        f"Candidates:\n{json.dumps(compact, ensure_ascii=False)}"
    )

    resp = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={key}",
        headers={"Content-Type": "application/json"},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        },
        timeout=25,
    )
    if resp.status_code in (400, 401, 403):
        raise RuntimeError(f"Gemini API error ({resp.status_code}) — check your GEMINI_API_KEY.")
    resp.raise_for_status()
    data = resp.json()

    raw_text = (
        data.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "")
        .strip()
    )
    cleaned = re.sub(r"^```(?:json)?|```$", "", raw_text, flags=re.MULTILINE).strip()
    parsed = json.loads(cleaned)

    valid_ids = {c["idx"] for c in candidates}
    for k in ("title_idx", "content_idx", "file_idx", "submit_idx"):
        val = parsed.get(k)
        if not isinstance(val, int) or val not in valid_ids:
            parsed[k] = None
    return parsed


def build_steps_from_detection(
    candidates: list[dict[str, Any]],
    detection: dict[str, Any],
    include_file: bool = True,
) -> list[RecordedStep]:
    """Convert detected candidate indices into RecordedStep objects for RecordedSitePlugin."""
    by_idx = {c["idx"]: c for c in candidates}
    steps: list[RecordedStep] = []

    def _add(idx_key: str, action: str, prefix: str, value: str = "") -> None:
        idx = detection.get(idx_key)
        if idx is None or idx not in by_idx:
            return
        c = by_idx[idx]
        sels = [s for s in c.get("selectors", []) if s]
        if not sels:
            return
        desc = c.get("label") or c.get("placeholder") or c.get("name") or c.get("text") or sels[0]
        steps.append(
            RecordedStep(
                action=action,
                selector=sels[0],
                selectors=sels,
                value=value,
                label=f"{prefix}: {desc[:40]}",
            )
        )

    _add("guest_idx", "fill_text", "AI Guest Name", value="AlexMiller")
    _add("title_idx", "fill_title", "AI Title")
    _add("content_idx", "fill_content", "AI Content")
    if include_file or detection.get("content_idx") is None:
        _add("file_idx", "upload_pdf", "AI Upload PDF")
    _add("submit_idx", "click", "AI Submit")
    return steps

