"""Minimal PDF writer for tests.

Building the fixtures by hand keeps the test environment free of any
PDF-writing library: these PDFs contain exactly the lines the tests assert on.
"""

from __future__ import annotations


def _escape(text: str) -> str:
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def build_pdf(pages: list[list[str]], *, with_javascript: bool = False) -> bytes:
    """Return a multi-page PDF with one text line per list entry."""
    page_count = max(1, len(pages))
    font_number = 3 + 2 * page_count
    script_number = font_number + 1

    objects: list[bytes] = []
    open_action = f" /OpenAction {script_number} 0 R" if with_javascript else ""
    catalog = f"<< /Type /Catalog /Pages 2 0 R{open_action} >>"
    objects.append(catalog.encode())
    kids = " ".join(f"{3 + 2 * index} 0 R" for index in range(page_count))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode())

    for index in range(page_count):
        lines = pages[index] if index < len(pages) else []
        content_number = 4 + 2 * index
        objects.append(
            (
                "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                f"/Resources << /Font << /F1 {font_number} 0 R >> >> "
                f"/Contents {content_number} 0 R >>"
            ).encode()
        )
        operations = "\n".join(
            f"BT /F1 11 Tf 56 {800 - position * 18} Td ({_escape(line)}) Tj ET"
            for position, line in enumerate(lines)
        )
        stream = operations.encode()
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")

    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    if with_javascript:
        objects.append(b"<< /S /JavaScript /JS (app.alert\\(1\\)) >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"

    xref_at = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref_at,
    )
    return bytes(out)


SAMPLE_PAGES: list[list[str]] = [
    [
        "Mario Rossi",
        "Backend Engineer",
        "mario.rossi@example.com",
        "+39 333 1234567",
        "linkedin.com/in/mariorossi",
        "PROFILO",
        "Backend engineer con 6 anni di esperienza su API e dati.",
        "ESPERIENZA",
        "Senior Backend Engineer - Acme Srl 2021 - presente",
        "- Progettato API FastAPI per 40k richieste al giorno",
        "- Migrato il database a PostgreSQL 16",
        "Junior Developer | Studio Bianchi 2019 - 2021",
        "- Sviluppo di gestionali interni",
    ],
    [
        "ISTRUZIONE",
        "Laurea Magistrale in Informatica - Universita di Milano 2017 - 2019",
        "COMPETENZE",
        "Linguaggi: Python, SQL, TypeScript",
        "Strumenti: Docker, Git, GitHub Actions",
        "LINGUE",
        "Italiano: madrelingua",
        "Inglese: B2",
        "PROGETTI",
        "Tracker spese personali, open source",
    ],
]


def build_sample_cv(*, with_javascript: bool = False) -> bytes:
    return build_pdf(SAMPLE_PAGES, with_javascript=with_javascript)


CV_TEXT_MARKERS = ("Mario Rossi", "Acme Srl", "Universita di Milano")


def build_image_only_cv(*, dpi: int = 300) -> bytes:
    """Rasterise the first sample page into an image-only PDF (a simulated scan).

    The page is rendered with pypdfium2 and embedded as a JPEG XObject through
    pikepdf, so the result has no text layer at all: only OCR can read it.
    """
    import io

    import pikepdf
    import pypdfium2 as pdfium
    from PIL import Image  # noqa: F401 - imported for the plugin registration

    source = pdfium.PdfDocument(build_pdf(SAMPLE_PAGES[:1]))
    try:
        image = source[0].render(scale=dpi / 72).to_pil().convert("RGB")
    finally:
        source.close()

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=92)
    width, height = image.size
    image.close()

    page_width = width * 72.0 / dpi
    page_height = height * 72.0 / dpi

    pdf = pikepdf.new()
    try:
        page = pdf.add_blank_page(page_size=(page_width, page_height))
        stream = pdf.make_stream(buffer.getvalue())
        stream.Type = pikepdf.Name.XObject
        stream.Subtype = pikepdf.Name.Image
        stream.Width = width
        stream.Height = height
        stream.ColorSpace = pikepdf.Name.DeviceRGB
        stream.BitsPerComponent = 8
        stream.Filter = pikepdf.Name.DCTDecode
        page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=stream))
        page.Contents = pdf.make_stream(
            f"q {page_width:.2f} 0 0 {page_height:.2f} 0 0 cm /Im0 Do Q".encode("ascii")
        )
        out = io.BytesIO()
        pdf.save(out)
    finally:
        pdf.close()
    return out.getvalue()
