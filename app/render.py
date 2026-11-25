"""Render a normalised CV to PDF.

The layout lives in HTML + CSS, so the PDF is a *new* document: the uploaded
original is never rewritten. WeasyPrint is preferred when the GTK runtime is
available; xhtml2pdf (pure pip) is the portable fallback. Every produced PDF is
reopened with pypdfium2 before being returned.
"""

from __future__ import annotations

import html
from collections.abc import Mapping
from io import BytesIO
from typing import Any

import pypdfium2 as pdfium

from app import errors
from app.config import get_settings
from app.logging import get_logger

logger = get_logger("render")

TEMPLATES = frozenset({"classic", "compact"})

_CSS = """
@page { size: A4; margin: 18mm 16mm; }
body { font-family: Helvetica, Arial, sans-serif; font-size: 10.5pt; color: #1a1a1a;
       line-height: 1.38; }
h1 { font-size: 20pt; margin: 0 0 2mm; letter-spacing: 0.4pt; }
.contact, .links { margin: 0 0 1mm; font-size: 9.5pt; color: #444; }
h2 { font-size: 11pt; text-transform: uppercase; letter-spacing: 1pt; margin: 5mm 0 2mm;
     border-bottom: 0.6pt solid #999; padding-bottom: 1mm; }
p { margin: 0 0 1mm; }
.entry { margin: 2mm 0 0; }
.title { font-weight: bold; }
.dates { color: #555; font-size: 9pt; }
ul { margin: 1mm 0 2mm 5mm; padding: 0; }
li { margin: 0 0 0.8mm; }
"""


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


# Il renderer usa i font base-14 (Latin-1): i trattini tipografici e gli spazi
# esotici non sono codificabili e nell'output diventano caratteri sbagliati.
_REPLACEMENTS = {
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2212": "-",
    "\u00a0": " ",
    "\u202f": " ",
    "\u2009": " ",
    "\u200b": "",
}


_TRANSLATION = str.maketrans(_REPLACEMENTS)


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).translate(_TRANSLATION).strip()


def _as_dict(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else []


def _dates(start: Any, end: Any) -> str:
    first, last = _text(start), _text(end)
    if first and last:
        return f"{first} – {last}"
    return first or last


def _section(title: str, body: list[str]) -> str:
    inner = "".join(part for part in body if part)
    return f"<h2>{_esc(title)}</h2>{inner}" if inner else ""


def _build_html(content: Mapping[str, Any]) -> str:
    basics = _as_dict(content.get("basics"))
    if _text(content.get("kind")) == "cover_letter":
        return _build_letter_html(content, basics)
    contact = [
        _text(basics.get("headline")),
        _text(basics.get("email")),
        _text(basics.get("phone")),
        _text(basics.get("location")),
    ]
    parts: list[str] = [f"<h1>{_esc(_text(basics.get('name')) or 'Curriculum Vitae')}</h1>"]
    contact = [item for item in contact if item]
    if contact:
        parts.append('<p class="contact">' + " · ".join(_esc(item) for item in contact) + "</p>")
    links = [_text(item) for item in _as_list(basics.get("links")) if _text(item)]
    if links:
        parts.append('<p class="links">' + " · ".join(_esc(item) for item in links) + "</p>")

    summary = _text(content.get("summary"))
    if summary:
        parts.append(_section("Profilo", [f"<p>{_esc(summary)}</p>"]))

    work_html: list[str] = []
    for item in _as_list(content.get("work")):
        entry = _as_dict(item)
        head = " — ".join(
            value for value in (_text(entry.get("role")), _text(entry.get("company"))) if value
        )
        if not head:
            continue
        dates = _dates(entry.get("start"), entry.get("end"))
        block = [f'<p class="entry"><span class="title">{_esc(head)}</span>']
        if dates:
            block.append(f'<span class="dates"> · {_esc(dates)}</span>')
        block.append("</p>")
        highlights = [_text(h) for h in _as_list(entry.get("highlights")) if _text(h)]
        if highlights:
            block.append("<ul>" + "".join(f"<li>{_esc(h)}</li>" for h in highlights) + "</ul>")
        work_html.append("".join(block))
    parts.append(_section("Esperienza", work_html))

    education_html: list[str] = []
    for item in _as_list(content.get("education")):
        entry = _as_dict(item)
        head = " — ".join(
            value
            for value in (_text(entry.get("degree")), _text(entry.get("institution")))
            if value
        )
        if not head:
            continue
        dates = _dates(entry.get("start"), entry.get("end"))
        block = [f'<p class="entry"><span class="title">{_esc(head)}</span>']
        if dates:
            block.append(f'<span class="dates"> · {_esc(dates)}</span>')
        block.append("</p>")
        details = [_text(d) for d in _as_list(entry.get("details")) if _text(d)]
        if details:
            block.append("<ul>" + "".join(f"<li>{_esc(d)}</li>" for d in details) + "</ul>")
        education_html.append("".join(block))
    parts.append(_section("Istruzione", education_html))

    skills_html: list[str] = []
    for item in _as_list(content.get("skills")):
        entry = _as_dict(item)
        keywords = [_text(k) for k in _as_list(entry.get("keywords")) if _text(k)]
        label = _text(entry.get("label"))
        if not keywords and not label:
            continue
        joined = ", ".join(keywords)
        if label and joined:
            skills_html.append(f"<p><strong>{_esc(label)}</strong>: {_esc(joined)}</p>")
        else:
            skills_html.append(f"<p>{_esc(label or joined)}</p>")
    parts.append(_section("Competenze", skills_html))

    languages_html = [
        f"<li>{_esc(_text(_as_dict(item).get('language'))) or 'Lingua'}"
        + (
            f" — {_esc(_text(_as_dict(item).get('level')))}"
            if _text(_as_dict(item).get("level"))
            else ""
        )
        + "</li>"
        for item in _as_list(content.get("languages"))
        if _text(_as_dict(item).get("language"))
    ]
    parts.append(
        _section("Lingue", ["<ul>" + "".join(languages_html) + "</ul>"] if languages_html else [])
    )

    for item in _as_list(content.get("sections")):
        entry = _as_dict(item)
        title = _text(entry.get("title"))
        lines = [_text(line) for line in _as_list(entry.get("lines")) if _text(line)]
        if not title or not lines:
            continue
        bullets = "".join(f"<li>{_esc(line)}</li>" for line in lines)
        parts.append(_section(title, [f"<ul>{bullets}</ul>"]))

    # I blocchi prodotti dal tailoring sono aggiunti come sezione dedicata:
    # l'originale resta intatto e il PDF inviato contiene l'adattamento approvato.
    for item in _as_list(content.get("tailored_sections")):
        entry = _as_dict(item)
        heading = _text(entry.get("heading")) or "Adattamento"
        lines = [
            _text(_as_dict(line).get("text"))
            for line in _as_list(entry.get("items"))
            if _text(_as_dict(line).get("text"))
        ]
        if not lines:
            continue
        bullets = "".join(f"<li>{_esc(line)}</li>" for line in lines)
        parts.append(_section(f"Adattamento · {heading}", [f"<ul>{bullets}</ul>"]))

    body = "".join(part for part in parts if part)
    if not content.get("work") and not content.get("education") and _text(content.get("text")):
        # Last resort: a raw-text CV still becomes a readable PDF.
        paragraphs = [line for line in _text(content["text"]).splitlines() if line.strip()]
        body += _section("Curriculum", [f"<p>{_esc(line)}</p>" for line in paragraphs])

    return (
        '<!doctype html><html lang="it"><head><meta charset="utf-8">'
        f"<style>{_CSS}</style></head><body>{body}</body></html>"
    )


def _build_letter_html(content: Mapping[str, Any], basics: Mapping[str, Any]) -> str:
    """A letter is a separate document, never a CV with the title changed."""
    name = _text(basics.get("name")) or "Lettera di presentazione"
    contact = [
        _text(basics.get("email")),
        _text(basics.get("phone")),
        _text(basics.get("location")),
    ]
    contact = [item for item in contact if item]
    parts = [f"<h1>{_esc(name)}</h1>"]
    if contact:
        parts.append('<p class="contact">' + " · ".join(_esc(item) for item in contact) + "</p>")
    text = _text(content.get("text"))
    paragraphs = [line.strip() for line in text.split("\n") if line.strip()]
    if paragraphs:
        parts.append("".join(f"<p>{_esc(line)}</p>" for line in paragraphs))
    body = "".join(parts)
    return (
        '<!doctype html><html lang="it"><head><meta charset="utf-8">'
        f"<style>{_CSS}</style></head><body>{body}</body></html>"
    )


def pick_renderer() -> str:
    """Best-effort name of the renderer a render would use.

    ``auto`` prefers WeasyPrint but only when it imports; on Windows the GTK
    runtime is usually absent, so xhtml2pdf is the effective backend. Use
    ``scripts/renderer_probe.py`` to confirm it by actually rendering.
    """
    choice = get_settings().renderer
    if choice in {"weasyprint", "xhtml2pdf"}:
        return choice
    try:
        import weasyprint  # noqa: F401
    except Exception:  # noqa: BLE001 - a missing native library is expected on Windows
        return "xhtml2pdf"
    return "weasyprint"


def _html_to_pdf(markup: str) -> tuple[bytes, str]:
    choice = get_settings().renderer
    if choice in {"auto", "weasyprint"}:
        try:
            from weasyprint import HTML

            buffer = BytesIO()
            HTML(string=markup).write_pdf(buffer)
            return buffer.getvalue(), "weasyprint"
        except ImportError:
            if choice == "weasyprint":
                raise errors.renderer_unavailable(
                    "WeasyPrint is not installed; install the 'weasyprint' extra."
                ) from None
        except Exception as exc:  # noqa: BLE001 - missing Pango/DLL must not be fatal
            logger.warning("weasyprint_failed", extra={"reason": exc.__class__.__name__})
            if choice == "weasyprint":
                raise errors.render_failed("WeasyPrint could not render the document.") from exc

    try:
        from xhtml2pdf import pisa
    except ImportError as exc:
        raise errors.renderer_unavailable(
            "No PDF renderer is available: install xhtml2pdf or the 'weasyprint' extra."
        ) from exc

    buffer = BytesIO()
    result = pisa.CreatePDF(BytesIO(markup.encode("utf-8")), dest=buffer, encoding="utf-8")
    if result.err or not buffer.getvalue():
        raise errors.render_failed("The PDF renderer rejected the document.")
    return buffer.getvalue(), "xhtml2pdf"


def _quality_check(pdf_bytes: bytes) -> int:
    try:
        document = pdfium.PdfDocument(pdf_bytes)
    except Exception as exc:  # noqa: BLE001 - any pdfium failure means a bad PDF
        raise errors.render_failed("The rendered PDF is not readable.") from exc
    try:
        pages = len(document)
    finally:
        document.close()
    if pages < 1:
        raise errors.render_failed("The rendered PDF has no pages.")
    return pages


def render_pdf(content: Mapping[str, Any], template: str = "classic") -> bytes:
    """Render ``content`` (normalised CV) and return a verified PDF."""
    if template not in TEMPLATES:
        raise errors.bad_request(f"Unknown template: {template}")
    if not content:
        raise errors.bad_request("Nothing to render: the CV version is empty.")

    pdf_bytes, engine = _html_to_pdf(_build_html(content))
    pages = _quality_check(pdf_bytes)
    logger.info(
        "render_ok",
        extra={"bytes_out": len(pdf_bytes), "template": template, "engine": engine},
    )
    if pages > 4:
        logger.warning("render_long", extra={"pages_out": pages})
    return pdf_bytes
