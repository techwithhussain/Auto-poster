"""Local Folder (.pdf/.txt/.md/.docx) & 1-Template Bulk Content Sources."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from src.config import PostItem

SUPPORTED_EXTENSIONS = {".pdf", ".txt", ".md", ".docx"}


def _natural_sort_key(path: Path) -> list[object]:
    parts = re.split(r"(\d+)", path.name.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def _read_txt_or_md(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").strip()


def _read_docx(path: Path) -> str:
    with zipfile.ZipFile(path, "r") as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for p in root.iter():
        if p.tag.endswith("}p"):
            texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
            line = "".join(texts).strip()
            if line:
                paragraphs.append(line)
    return "\n\n".join(paragraphs).strip()


def _join_wrapped_lines(chunks: list[tuple[float, float, str]], body_fs: float) -> str:
    """Reconstruct clean paragraphs & headings from PDF text chunks using font size & Y-gaps."""
    out_parts: list[str] = []
    cur_line = ""
    prev_y: float | None = None

    def _flush() -> None:
        nonlocal cur_line
        cleaned = re.sub(r"\s+", " ", cur_line).strip()
        if cleaned:
            out_parts.append(cleaned)
        cur_line = ""

    for y, fs, raw in chunks:
        txt = re.sub(r"\s+", " ", raw).strip()
        if not txt:
            continue
        is_heading = fs > body_fs + 1.5
        if is_heading:
            _flush()
            out_parts.append(txt)
            prev_y = y
            continue

        # Detect real PDF paragraph break when vertical gap exceeds ~1.8x font size
        if prev_y is not None and abs(y - prev_y) > max(body_fs * 1.85, 28.0):
            _flush()

        if not cur_line:
            cur_line = txt
        elif cur_line.endswith("-") and txt and txt[0].isdigit():
            cur_line += txt
        else:
            cur_line += " " + txt

        if cur_line.endswith((".", "!", "?")) and len(cur_line) > 220:
            _flush()

        prev_y = y

    _flush()
    return "\n\n".join(out_parts).strip()


def _read_pdf_title_and_body(path: Path, fallback_title: str) -> tuple[str, str]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if not reader.pages:
        return fallback_title, ""

    first_chunks: list[tuple[float, float, str]] = []

    def _visitor(text, cm, tm, font_dict, font_size):
        if text and text.strip():
            first_chunks.append((float(tm[5] if tm else 0.0), float(font_size or 12.0), text))

    reader.pages[0].extract_text(visitor_text=_visitor)

    extra_pages: list[str] = []
    for pg in reader.pages[1:]:
        pg_chunks: list[tuple[float, float, str]] = []
        pg.extract_text(
            visitor_text=lambda t, cm, tm, fd, fs, acc=pg_chunks: acc.append(
                (float(tm[5] if tm else 0.0), float(fs or 12.0), t)
            )
            if t and t.strip()
            else None
        )
        if pg_chunks:
            sizes = [s for _, s, _ in pg_chunks]
            b_fs = min(sizes)
            extra_pages.append(_join_wrapped_lines(pg_chunks, b_fs))

    if not first_chunks:
        raw = "\n\n".join(p for p in extra_pages if p).strip()
        if not raw:
            return fallback_title, ""
        return _split_title_and_body(raw, fallback_title)

    # Detect multi-line Title at top of Page 1 using font size
    top_fs = first_chunks[0][1]
    smaller_sizes = [s for _, s, _ in first_chunks if s < top_fs - 1.5]
    body_fs = min(smaller_sizes) if smaller_sizes else top_fs

    title_parts: list[str] = []
    body_start_idx = 0
    if smaller_sizes:
        for idx, (_y, fs, txt) in enumerate(first_chunks):
            if fs >= top_fs - 0.5 and idx < 8:
                title_parts.append(re.sub(r"\s+", " ", txt).strip())
                body_start_idx = idx + 1
            else:
                break

    body_chunks = first_chunks[body_start_idx:]
    page1_body = _join_wrapped_lines(body_chunks, body_fs)
    full_body = "\n\n".join(p for p in [page1_body, *extra_pages] if p).strip()

    if title_parts:
        title = re.sub(r"\s+", " ", " ".join(title_parts)).strip()
        return title, full_body or title

    raw_p0 = (reader.pages[0].extract_text() or "").strip()
    if raw_p0:
        title, p0_body = _split_title_and_body(raw_p0, fallback_title)
        body_all = "\n\n".join(p for p in [p0_body, *extra_pages] if p).strip()
        return title, body_all or title
    return _split_title_and_body(full_body, fallback_title)


def _split_title_and_body(raw_text: str, fallback_title: str) -> tuple[str, str]:
    lines = [ln.strip() for ln in raw_text.splitlines()]
    non_empty = [ln for ln in lines if ln]
    if not non_empty:
        return fallback_title, ""
    if len(non_empty) == 1:
        return fallback_title, non_empty[0]

    first = non_empty[0]
    first_idx = raw_text.find(first)
    rest = raw_text[first_idx + len(first) :].strip() if first_idx >= 0 else "\n".join(non_empty[1:])
    if len(first) > 160:
        return fallback_title, raw_text.strip()
    return first, rest or first


def load_posts_from_local_folder(folder_path: str | Path) -> list[PostItem]:
    """Load all .pdf, .txt, .md, and .docx files from a local folder as PostItem entries."""
    folder = Path(str(folder_path).strip().strip('"'))
    # Scope Sheet duplicate checks to this folder, so '1.pdf' in a new folder is not skipped
    try:
        source_id = "folder:" + str(folder.resolve()).replace("\\", "/").lower()
    except Exception:
        source_id = "folder:" + str(folder).replace("\\", "/").lower()
    if not folder.exists() or not folder.is_dir():
        raise ValueError(f"Local folder not found: {folder}")

    files = sorted(
        (f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS),
        key=_natural_sort_key,
    )
    if not files:
        raise ValueError(f"No .pdf, .txt, .md, or .docx files found in: {folder}")

    items: list[PostItem] = []
    for f in files:
        ext = f.suffix.lower()
        fallback = f.stem.replace("_", " ").replace("-", " ").strip()
        try:
            if ext == ".pdf":
                title, body = _read_pdf_title_and_body(f, fallback_title=fallback)
                if not body and title == fallback:
                    continue
            else:
                if ext in (".txt", ".md"):
                    raw = _read_txt_or_md(f)
                elif ext == ".docx":
                    raw = _read_docx(f)
                else:
                    continue
                if not raw:
                    continue
                title, body = _split_title_and_body(raw, fallback_title=fallback)
        except Exception as exc:
            raise RuntimeError(f"Could not read '{f.name}': {exc}") from exc

        items.append(
            PostItem(
                tab_id=f"local:{f.name}",
                tab_name=f.name,
                title=title,
                description=body,
                tags=[],
                source_id=source_id,
            )
        )

    if not items:
        raise ValueError(f"All files in '{folder}' were empty or unreadable.")
    return items


def generate_posts_from_template(
    title_template: str,
    body_template: str,
    keywords_raw: str | list[str],
) -> list[PostItem]:
    """Generate bulk PostItem entries from 1 template + a list of keywords/airlines.

    Supports `{{keyword}}`, `{{airline}}`, `{{name}}`, `{{topic}}`, and optional
    pipe-separated extra value `Emirates | +1-800-555-0199` -> `{{phone}}`.
    """
    t_tpl = title_template.strip()
    b_tpl = body_template.strip()
    if not t_tpl or not b_tpl:
        raise ValueError("Both Title Template and Content Template are required.")

    if isinstance(keywords_raw, str):
        lines = [ln.strip() for ln in keywords_raw.splitlines() if ln.strip()]
    else:
        lines = [str(ln).strip() for ln in keywords_raw if str(ln).strip()]

    if not lines:
        raise ValueError("Enter at least 1 keyword / airline (one per line).")

    items: list[PostItem] = []
    for idx, line in enumerate(lines, start=1):
        parts = [p.strip() for p in line.split("|")]
        kw = parts[0]
        phone = parts[1] if len(parts) > 1 else ""

        def _render(tpl: str) -> str:
            out = re.sub(r"\{\{\s*(keyword|airline|name|topic)\s*\}\}", kw, tpl, flags=re.IGNORECASE)
            out = re.sub(r"\{\s*(keyword|airline|name|topic)\s*\}", kw, out, flags=re.IGNORECASE)
            if phone:
                out = re.sub(r"\{\{\s*phone\s*\}\}", phone, out, flags=re.IGNORECASE)
            return out

        title = _render(t_tpl)
        body = _render(b_tpl)
        slug = re.sub(r"[^a-z0-9]+", "-", kw.lower()).strip("-")[:32] or str(idx)
        items.append(
            PostItem(
                tab_id=f"tpl:{idx}:{slug}",
                tab_name=f"Tpl {idx} ({kw[:24]})",
                title=title,
                description=body,
                tags=[],
            )
        )
    return items

