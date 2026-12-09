"""Resilient browser action recorder and custom website recipe storage."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class RecordedStep:
    """A single recorded browser interaction step with fallback selectors."""

    action: str  # "fill_title" | "fill_content" | "upload_pdf" | "click" | "fill_text"
    selector: str
    selectors: list[str] = field(default_factory=list)
    value: str = ""
    label: str = ""

    def all_selectors(self) -> list[str]:
        seen: list[str] = []
        for s in [self.selector, *self.selectors]:
            s_clean = s.strip()
            if s_clean and s_clean not in seen:
                seen.append(s_clean)
        return seen


@dataclass
class SiteRecipe:
    """Saved automation recipe for a user-taught website."""

    key: str
    display_name: str
    post_url: str
    login_url: str
    steps: list[RecordedStep] = field(default_factory=list)
    prefer_pdf_url: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "display_name": self.display_name,
            "post_url": self.post_url,
            "login_url": self.login_url,
            "prefer_pdf_url": self.prefer_pdf_url,
            "steps": [asdict(s) for s in self.steps],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SiteRecipe:
        steps: list[RecordedStep] = []
        for s in data.get("steps", []):
            steps.append(
                RecordedStep(
                    action=s["action"],
                    selector=s.get("selector", ""),
                    selectors=list(s.get("selectors", [])),
                    value=s.get("value", ""),
                    label=s.get("label", ""),
                )
            )
        return cls(
            key=data["key"],
            display_name=data["display_name"],
            post_url=data["post_url"],
            login_url=data.get("login_url") or data["post_url"],
            steps=steps,
            prefer_pdf_url=bool(data.get("prefer_pdf_url", False)),
        )


def slugify_site_key(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", name.strip().lower()).strip("_")
    return f"custom_{slug or 'site'}"


def save_recipe(custom_dir: Path, recipe: SiteRecipe) -> Path:
    custom_dir.mkdir(parents=True, exist_ok=True)
    path = custom_dir / f"{recipe.key}.json"
    path.write_text(json.dumps(recipe.to_dict(), indent=2), encoding="utf-8")
    return path


def load_all_recipes(custom_dir: Path) -> list[SiteRecipe]:
    if not custom_dir.exists():
        return []
    recipes: list[SiteRecipe] = []
    for p in sorted(custom_dir.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            recipes.append(SiteRecipe.from_dict(data))
        except Exception:
            continue
    return recipes


RECORDER_INIT_JS = r"""
(() => {
    if (window.__apRecorderInstalled) return;
    window.__apRecorderInstalled = true;

    function isDynamicId(id) {
        if (!id) return true;
        if (/^(:r|ember|react|yui|mui|headlessui|radix)/.test(id)) return true;
        if (/\d{5,}/.test(id)) return true;
        return false;
    }

    function getFallbackSelectors(el) {
        if (!el || el.nodeType !== 1) return [];
        const sels = [];
        const tag = el.tagName.toLowerCase();

        const name = el.getAttribute("name");
        if (name) sels.push(tag + '[name="' + name.replace(/"/g, '\\"') + '"]');

        if (el.id && !isDynamicId(el.id)) {
            sels.push("#" + CSS.escape(el.id));
        }

        for (const attr of ["data-testid", "data-qa", "aria-label", "placeholder"]) {
            const v = el.getAttribute(attr);
            if (v && v.length <= 60) {
                sels.push(tag + '[' + attr + '="' + v.replace(/"/g, '\\"') + '"]');
            }
        }

        if (el.isContentEditable) {
            const cls = (el.className || "").toString().trim().split(/\s+/).filter(Boolean).slice(0, 2);
            if (cls.length) sels.push(tag + "." + cls.map(c => CSS.escape(c)).join(".") + '[contenteditable="true"]');
            sels.push('[contenteditable="true"]');
        }

        const type = el.getAttribute("type");
        const val = el.getAttribute("value");
        if (tag === "input" && (type === "submit" || type === "button") && val) {
            sels.push('input[type="' + type + '"][value="' + val.replace(/"/g, '\\"') + '"]');
        }

        if (tag === "button" || el.getAttribute("role") === "button") {
            const txt = (el.innerText || "").trim();
            if (txt && txt.length <= 40) {
                sels.push(tag + ':has-text("' + txt.replace(/"/g, '\\"') + '")');
            }
        }

        if (tag === "input" && type === "file") {
            sels.push('input[type="file"]');
        }

        // Structural fallback
        const parts = [];
        let cur = el;
        while (cur && cur.nodeType === 1 && parts.length < 4) {
            let sel = cur.tagName.toLowerCase();
            if (cur.id && !isDynamicId(cur.id)) {
                parts.unshift("#" + CSS.escape(cur.id));
                break;
            }
            const parent = cur.parentElement;
            if (parent) {
                const siblings = Array.from(parent.children).filter(c => c.tagName === cur.tagName);
                if (siblings.length > 1) {
                    sel += ":nth-of-type(" + (siblings.indexOf(cur) + 1) + ")";
                }
            }
            parts.unshift(sel);
            cur = parent;
        }
        if (parts.length) sels.push(parts.join(" > "));

        return Array.from(new Set(sels));
    }

    function sendEvent(payload) {
        if (typeof window.__apRecordEvent === "function") {
            window.__apRecordEvent(payload);
        }
    }

    const lastValues = new WeakMap();

    function flushEditable(el) {
        if (!el || el.nodeType !== 1) return;
        const tag = el.tagName;
        if (tag === "INPUT" && ["submit", "button", "checkbox", "radio", "file"].includes(el.type)) return;

        let val = "";
        let action = "fill_text";
        let label = "";

        if (tag === "INPUT" || tag === "TEXTAREA") {
            val = (el.value || "").trim();
            label = (el.placeholder || el.name || el.id || tag).slice(0, 35);
            if (tag === "TEXTAREA") action = "fill_content";
        } else if (el.isContentEditable) {
            val = (el.innerText || "").trim();
            label = "Rich Text Editor";
            action = "fill_content";
        } else {
            return;
        }

        if (!val || lastValues.get(el) === val) return;
        lastValues.set(el, val);

        const sels = getFallbackSelectors(el);
        if (!sels.length) return;
        sendEvent({
            action,
            selector: sels[0],
            selectors: sels,
            value: val,
            label
        });
    }

    document.addEventListener("change", (e) => {
        const el = e.target;
        if (!el) return;
        if (el.tagName === "INPUT" && el.type === "file") {
            const sels = getFallbackSelectors(el);
            sendEvent({
                action: "upload_pdf",
                selector: sels[0] || 'input[type="file"]',
                selectors: sels.length ? sels : ['input[type="file"]'],
                value: "",
                label: "File Upload (" + (el.name || el.id || "file") + ")"
            });
            return;
        }
        if (el.tagName === "SELECT") {
            const sels = getFallbackSelectors(el);
            if (!sels.length) return;
            sendEvent({
                action: "select_option",
                selector: sels[0],
                selectors: sels,
                value: el.value || "",
                label: "Select (" + (el.name || el.id || "dropdown") + ")"
            });
            return;
        }
        if (el.tagName === "INPUT" && (el.type === "checkbox" || el.type === "radio") && el.checked) {
            const sels = getFallbackSelectors(el);
            if (!sels.length) return;
            sendEvent({
                action: "check",
                selector: sels[0],
                selectors: sels,
                value: el.value || "on",
                label: "Check (" + (el.name || el.id || el.type) + ")"
            });
            return;
        }
        flushEditable(el);
    }, true);

    document.addEventListener("focusout", (e) => {
        flushEditable(e.target);
    }, true);

    document.addEventListener("click", (e) => {
        // Flush active editable before processing a button click
        if (document.activeElement && document.activeElement !== e.target) {
            flushEditable(document.activeElement);
        }
        const raw = e.target;
        if (!raw) return;
        // Ignore clicks inside text inputs/editors (fill_* already focuses them)
        if (raw.tagName === "TEXTAREA" || raw.isContentEditable || (raw.closest && raw.closest("[contenteditable='true']"))) {
            return;
        }
        if (raw.tagName === "INPUT" && !["submit", "button", "checkbox", "radio"].includes(raw.type)) {
            return;
        }
        const el = raw.closest ? raw.closest("button, input[type='submit'], input[type='button'], a, [role='button']") : raw;
        if (!el) return;
        const sels = getFallbackSelectors(el);
        if (!sels.length) return;
        const txt = (el.innerText || el.value || el.getAttribute("aria-label") || el.tagName).trim().slice(0, 35);
        sendEvent({
            action: "click",
            selector: sels[0],
            selectors: sels,
            value: "",
            label: "Click: " + txt
        });
    }, true);
})();
"""
