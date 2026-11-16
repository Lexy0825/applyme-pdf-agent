"""Identify the effective HTML→PDF backend by rendering and reading back a PDF.

Usage: python PDF_Agent/scripts/renderer_probe.py

Exits non-zero if the produced PDF cannot be reopened with pypdfium2 or read
with pdfplumber.
"""

from __future__ import annotations

import sys
from io import BytesIO
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVICE_DIR))
sys.path.insert(0, str(SERVICE_DIR / "tests"))

import pdfplumber  # noqa: E402
import pypdfium2 as pdfium  # noqa: E402

from app.render import pick_renderer, render_pdf  # noqa: E402

CONTENT = {
    "basics": {
        "name": "Mario Rossi",
        "headline": "Backend Engineer",
        "email": "mario.rossi@example.com",
        "links": ["linkedin.com/in/mariorossi"],
    },
    "summary": "Backend engineer con 6 anni di esperienza su API e dati.",
    "work": [
        {
            "role": "Senior Backend Engineer",
            "company": "Acme Srl",
            "start": "2021",
            "end": "present",
            "highlights": ["Progettato API FastAPI", "Migrato il database a PostgreSQL 16"],
        }
    ],
    "education": [
        {
            "degree": "Laurea Magistrale in Informatica",
            "institution": "Universita di Milano",
            "start": "2017",
            "end": "2019",
        }
    ],
    "skills": [{"label": "Linguaggi", "keywords": ["Python", "SQL"]}],
    "languages": [{"language": "Italiano", "level": "madrelingua"}],
}

MARKERS = ("Mario Rossi", "Acme Srl", "Universita di Milano")


def main() -> int:
    print(f"renderer previsto da pick_renderer(): {pick_renderer()}")

    try:
        import weasyprint

        print(f"weasyprint importabile: {weasyprint.__version__}")
    except Exception as exc:  # noqa: BLE001 - reporting is the point
        print(f"weasyprint NON utilizzabile: {exc.__class__.__name__}: {exc}")

    try:
        from xhtml2pdf import pisa  # noqa: F401

        print("xhtml2pdf importabile: ok")
    except Exception as exc:  # noqa: BLE001 - reporting is the point
        print(f"xhtml2pdf NON utilizzabile: {exc.__class__.__name__}: {exc}")

    pdf_bytes = render_pdf(CONTENT, "classic")
    print(f"render: {len(pdf_bytes)} bytes, magic={pdf_bytes[:5]!r}")

    document = pdfium.PdfDocument(pdf_bytes)
    try:
        pages = len(document)
    finally:
        document.close()
    print(f"pypdfium2: riaperto, {pages} pagina/e")

    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    missing = [marker for marker in MARKERS if marker not in text]
    print(f"pdfplumber: {len(text)} caratteri, marker mancanti={missing}")

    ok = pages >= 1 and not missing
    print("PROBE OK" if ok else "PROBE FALLITO")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
