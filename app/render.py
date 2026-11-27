"""Render a normalised CV to PDF.

The layout lives in HTML + CSS, so the PDF is a *new* document: the uploaded
original is never rewritten. WeasyPrint is preferred when the GTK runtime is
available; xhtml2pdf (pure pip) is the portable fallback. Every produced PDF is
reopened with pypdfium2 before being returned.

Two templates exist and they genuinely change the output:

``classic``
    Monochrome, Helvetica, rules in grey. Maximum compatibility.
``modern``
    Accent colour on the name rule and section headings, and the profile photo
    from ``basics.photo`` in the top-right corner. Print-friendly: no dark
    bands, only thin accent rules, so it stays cheap on ink.

``compact`` is kept as an alias of ``classic`` so older callers do not break.
"""

from __future__ import annotations

import base64
import html
from collections.abc import Mapping
from io import BytesIO
from typing import Any

import pypdfium2 as pdfium

from app import errors
from app.config import get_settings
from app.logging import get_logger

logger = get_logger("render")

TEMPLATES = frozenset({"classic", "modern", "compact"})
_ALIASES = {"compact": "classic"}
_MAX_PHOTO_BYTES = 4 * 1024 * 1024

_INK = "#131F2E"
_ACCENT = "#1F6B4F"
_RULE = "#C9D2CE"

_BASE_CSS = """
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
table.head { width: 100%; border-collapse: collapse; margin: 0 0 2mm; }
table.head td { vertical-align: top; padding: 0; border: none; }
td.head-photo { width: 30mm; text-align: right; }
img.photo { width: 28mm; border: 0.6pt solid #999; }
"""

_MODERN_CSS = """
body { color: #131F2E; }
h1 { color: #131F2E; border-left: 2.6pt solid #1F6B4F; padding-left: 3mm; }
h2 { color: #1F6B4F; border-bottom: 0.6pt solid #C9D2CE; }
.contact { color: #3A4A5C; }
.dates { color: #3A4A5C; }
img.photo { border: 0.8pt solid #1F6B4F; }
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
        return f"{first} - {last}"
    return first or last


def _section(title: str, body: list[str]) -> str:
    inner = "".join(part for part in body if part)
    return f"<h2>{_esc(title)}</h2>{inner}" if inner else ""


def _css(template: str) -> str:
    """CSS for ``template``; ``modern`` adds the accent rules."""
    base = _BASE_CSS
    if _ALIASES.get(template, template) == "modern":
        return base + _MODERN_CSS
    return base


def _photo_source(content: Mapping[str, Any]) -> str | None:
    """Return a validated ``data:`` URL for ``basics.photo``, or ``None``.

    The image is embedded as a data URL: xhtml2pdf only reads images below its
    working directory, so a temp file outside it is silently dropped. Base64
    data URLs work in both backends and leave no file on disk.
    """
    photo = _as_dict(content.get("basics")).get("photo")
    if not isinstance(photo, str):
        return None
    header, _, payload = photo.partition(",")
    if not header.startswith("data:image/") or ";base64" not in header or not payload:
        return None
    try:
        raw = base64.b64decode(payload, validate=True)
    except Exception:  # noqa: BLE001 - a malformed photo must not break the CV
        return None
    if not raw or len(raw) > _MAX_PHOTO_BYTES:
        return None
    return photo.strip()


def _photo_tag(photo_src: str | None) -> str:
    if not photo_src:
        return ""
    return f'<img class="photo" src="{_esc(photo_src)}" alt="" />'


def _build_html(
    content: Mapping[str, Any],
    template: str = "classic",
    photo_src: str | None = None,
) -> str:
    basics = _as_dict(content.get("basics"))
    if _text(content.get("kind")) == "cover_letter":
        return _build_letter_html(content, basics, photo_src)

    contact = [
        item
        for item in (
            _text(basics.get("headline")),
            _text(basics.get("email")),
            _text(basics.get("phone")),
            _text(basics.get("location")),
        )
        if item
    ]
    links = [_text(item) for item in _as_list(basics.get("links")) if _text(item)]

    who: list[str] = [f"<h1>{_esc(_text(basics.get('name')) or 'Curriculum Vitae')}</h1>"]
    if contact:
        joined = " &middot; ".join(_esc(item) for item in contact)
        who.append(f'<p class="contact">{joined}</p>')
    if links:
        who.append('<p class="links">' + " &middot; ".join(_esc(item) for item in links) + "</p>")

    photo = _photo_tag(photo_src)
    if photo:
        header = (
            '<table class="head"><tr>'
            f'<td class="head-text">{"".join(who)}</td>'
            f'<td class="head-photo">{photo}</td>'
            "</tr></table>"
        )
    else:
        header = "".join(who)
    parts: list[str] = [header]

    summary = _text(content.get("summary"))
    if summary:
        parts.append(_section("Profilo", [f"<p>{_esc(summary)}</p>"]))

    work_html: list[str] = []
    for item in _as_list(content.get("work")):
        entry = _as_dict(item)
        head = " - ".join(
            value for value in (_text(entry.get("role")), _text(entry.get("company"))) if value
        )
        if not head:
            continue
        dates = _dates(entry.get("start"), entry.get("end"))
        block = [f'<p class="entry"><span class="title">{_esc(head)}</span>']
        if dates:
            block.append(f'<span class="dates"> &middot; {_esc(dates)}</span>')
        block.append("</p>")
        highlights = [_text(h) for h in _as_list(entry.get("highlights")) if _text(h)]
        if highlights:
            block.append("<ul>" + "".join(f"<li>{_esc(h)}</li>" for h in highlights) + "</ul>")
        work_html.append("".join(block))
    parts.append(_section("Esperienza", work_html))

    education_html: list[str] = []
    for item in _as_list(content.get("education")):
        entry = _as_dict(item)
        head = " - ".join(
            value
            for value in (_text(entry.get("degree")), _text(entry.get("institution")))
            if value
        )
        if not head:
            continue
        dates = _dates(entry.get("start"), entry.get("end"))
        block = [f'<p class="entry"><span class="title">{_esc(head)}</span>']
        if dates:
            block.append(f'<span class="dates"> &middot; {_esc(dates)}</span>')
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
            f" - {_esc(_text(_as_dict(item).get('level')))}"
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
        parts.append(_section(f"Adattamento &middot; {heading}", [f"<ul>{bullets}</ul>"]))

    body = "".join(part for part in parts if part)
    if not content.get("work") and not content.get("education") and _text(content.get("text")):
        # Last resort: a raw-text CV still becomes a readable PDF.
        paragraphs = [line for line in _text(content["text"]).splitlines() if line.strip()]
        body += _section("Curriculum", [f"<p>{_esc(line)}</p>" for line in paragraphs])

    return (
        '<!doctype html><html lang="it"><head><meta charset="utf-8">'
        f"<style>{_css(template)}</style></head><body>{body}</body></html>"
    )


def _build_letter_html(
    content: Mapping[str, Any],
    basics: Mapping[str, Any],
    photo_src: str | None = None,
) -> str:
    """A letter is a separate document, never a CV with the title changed."""
    name = _text(basics.get("name")) or "Lettera di presentazione"
    contact = [
        item
        for item in (
            _text(basics.get("email")),
            _text(basics.get("phone")),
            _text(basics.get("location")),
        )
        if item
    ]
    parts = [f"<h1>{_esc(name)}</h1>"]
    if contact:
        joined = " &middot; ".join(_esc(item) for item in contact)
        parts.append(f'<p class="contact">{joined}</p>')
    text = _text(content.get("text"))
    paragraphs = [line.strip() for line in text.split("\n") if line.strip()]
    if paragraphs:
        parts.append("".join(f"<p>{_esc(line)}</p>" for line in paragraphs))
    # The letter stays text-first: a photo would compete with the signature.
    body = "".join(parts)
    return (
        '<!doctype html><html lang="it"><head><meta charset="utf-8">'
        f"<style>{_css('classic')}</style></head><body>{body}</body></html>"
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
    result = pisa.CreatePDF(
        BytesIO(markup.encode("utf-8")),
        dest=buffer,
        encoding="utf-8",
    )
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


def render_pdf(content: Mapping[str, Any], template: str = "modern") -> bytes:
    """Render ``content`` (normalised CV) and return a verified PDF."""
    if template not in TEMPLATES:
        raise errors.bad_request(f"Unknown template: {template}")
    if not content:
        raise errors.bad_request("Nothing to render: the CV version is empty.")

    photo_src = _photo_source(content) if _text(content.get("kind")) != "cover_letter" else None
    markup = _build_html(content, template, photo_src)
    pdf_bytes, engine = _html_to_pdf(markup)

    pages = _quality_check(pdf_bytes)
    logger.info(
        "render_ok",
        extra={
            "bytes_out": len(pdf_bytes),
            "template": template,
            "engine": engine,
            "photo": bool(photo_src),
        },
    )
    if pages > 4:
        logger.warning("render_long", extra={"pages_out": pages})
    return pdf_bytes
