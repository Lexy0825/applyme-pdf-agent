"""PDF sanitisation with pikepdf.

Before any parser sees an upload, active content is removed: document-level
JavaScript, automatic actions and the name tree that carries embedded files.
The output is a new byte string; the uploaded file is never modified in place
and the service writes nothing to disk.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO

import pikepdf

from app import errors
from app.config import Settings

# Document-level keys that can execute or fetch something.
_ACTIVE_ROOT_KEYS = ("/OpenAction", "/AA", "/JavaScript", "/Names")


@dataclass(slots=True)
class SanitizedPdf:
    data: bytes
    pages: int
    removed: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def sanitize_pdf(raw: bytes, *, settings: Settings) -> SanitizedPdf:
    """Return a cleaned copy of ``raw``, or raise a 4xx ``ApiError``."""
    if not raw:
        raise errors.bad_request("The uploaded file is empty.")
    if not raw.startswith(b"%PDF-"):
        raise errors.bad_request("The uploaded file is not a PDF.")
    if len(raw) > settings.max_bytes:
        raise errors.payload_too_large(f"The file exceeds the {settings.max_bytes} byte limit.")

    try:
        pdf = pikepdf.open(BytesIO(raw), attempt_recovery=True)
    except pikepdf.PasswordError as exc:
        raise errors.bad_request("The PDF is password protected.") from exc
    except pikepdf.PdfError as exc:
        raise errors.bad_request("The file is not a readable PDF.") from exc

    removed: list[str] = []
    with pdf:
        if pdf.is_encrypted:
            raise errors.bad_request("The PDF is encrypted.")
        pages = len(pdf.pages)
        if pages == 0:
            raise errors.bad_request("The PDF has no pages.")
        if pages > settings.max_pages:
            raise errors.payload_too_large(
                f"The PDF has {pages} pages; the limit is {settings.max_pages}."
            )

        for key in _ACTIVE_ROOT_KEYS:
            if key in pdf.Root:
                del pdf.Root[key]
                removed.append(key)

        for page in pdf.pages:
            if "/AA" in page.obj:
                del page.obj["/AA"]
                removed.append("/Page/AA")

        buffer = BytesIO()
        pdf.save(
            buffer,
            object_stream_mode=pikepdf.ObjectStreamMode.generate,
            compress_streams=True,
        )

    data = buffer.getvalue()
    warnings: list[str] = []
    if removed:
        warnings.append(
            "Contenuto attivo rimosso dal PDF: " + ", ".join(sorted(set(removed))) + "."
        )
    return SanitizedPdf(data=data, pages=pages, removed=removed, warnings=warnings)
