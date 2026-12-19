"""Clean PDF generator for forum attachment uploads."""

from __future__ import annotations

import re
from pathlib import Path

from fpdf import FPDF


def _sanitize_filename(name: str, max_len: int = 60) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name).strip(" ._")
    cleaned = re.sub(r"_+", "_", cleaned)
    return (cleaned[:max_len] or "document").strip(" ._")


def _to_latin1_safe(text: str) -> str:
    """Fallback sanitizer for core Helvetica font if no Unicode TTF is found."""
    replacements = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2022": "*",
        "\u00a0": " ",
        "\u2192": "->",
        "\u21c6": "<->",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", errors="ignore").decode("latin-1")


def _clean_text(text: str) -> str:
    """Remove control/zero-width characters that can break PDF line layout."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b-\u200f\ufeff]", "", text)


def create_pdf_from_post(
    title: str,
    body: str,
    output_dir: Path,
    prefix: str = "",
    filename_override: str = "",
    image_path: Path | None = None,
) -> Path:
    """Generate a clean PDF file containing `title` and `body` and return its Path."""
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_name = filename_override or (f"{prefix}_{title}" if prefix else title)
    safe_name = _sanitize_filename(raw_name)
    pdf_path = output_dir / f"{safe_name}.pdf"

    pdf = FPDF()
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    font_name = "Helvetica"
    unicode_mode = False
    for ttf_path in (
        Path(r"C:\Windows\Fonts\segoeui.ttf"),
        Path(r"C:\Windows\Fonts\arial.ttf"),
    ):
        if ttf_path.exists():
            try:
                pdf.add_font("CustomFont", "", str(ttf_path))
                pdf.add_font("CustomFont", "B", str(ttf_path))
                font_name = "CustomFont"
                unicode_mode = True
                break
            except Exception:
                pass

    if unicode_mode:
        fallback_fonts: list[str] = []
        for idx, fb_path in enumerate(
            (
                Path(r"C:\Windows\Fonts\seguiemj.ttf"),
                Path(r"C:\Windows\Fonts\seguisym.ttf"),
            )
        ):
            if fb_path.exists():
                try:
                    fb_name = f"FallbackFont{idx}"
                    pdf.add_font(fb_name, "", str(fb_path))
                    fallback_fonts.append(fb_name)
                except Exception:
                    pass
        if fallback_fonts:
            try:
                pdf.set_fallback_fonts(fallback_fonts)
            except Exception:
                pass

    render_title = _clean_text(title if unicode_mode else _to_latin1_safe(title))
    render_body = _clean_text(body if unicode_mode else _to_latin1_safe(body))

    pdf.set_font(font_name, "B", 15)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, 8, render_title, wrapmode="CHAR")
    pdf.ln(4)

    pdf.set_font(font_name, "", 11)
    for line in render_body.splitlines():
        clean_line = line.strip()
        pdf.set_x(pdf.l_margin)
        if not clean_line:
            pdf.ln(3)
        else:
            pdf.multi_cell(pdf.epw, 6, clean_line, wrapmode="CHAR")

    if image_path and Path(image_path).is_file():
        try:
            from PIL import Image

            with Image.open(image_path) as im:
                iw, ih = im.size
            render_w = min(pdf.epw, 155.0)
            render_h = render_w * (ih / max(1, iw))
            if pdf.get_y() + 8 + render_h > pdf.page_break_trigger:
                pdf.add_page()
            else:
                pdf.ln(6)
            pdf.image(str(image_path), x=pdf.l_margin, w=render_w)
        except Exception:
            pass

    pdf.output(str(pdf_path))
    return pdf_path
