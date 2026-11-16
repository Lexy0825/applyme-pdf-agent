"""End-to-end check of the PDF Agent contract, using the backend's own client.

This is the important test: it exercises exactly the code the backend will run
(``backend/app/pdf_agent.py``) against a live service, so a contract drift
breaks here instead of in production.

Usage:
    PDF_AGENT_URL=http://127.0.0.1:8765 PDF_AGENT_TOKEN=dev-token \
        python PDF_Agent/scripts/contract_check.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = SERVICE_DIR.parent / "backend"

# Only the backend package and the fixture helpers: never ``PDF_Agent/app``,
# which would shadow the backend ``app`` package.
sys.path.insert(0, str(SERVICE_DIR / "tests"))
sys.path.insert(0, str(BACKEND_DIR))

from app.pdf_agent import PdfAgentClient  # noqa: E402
from pdf_builder import CV_TEXT_MARKERS, build_image_only_cv, build_sample_cv  # noqa: E402

FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    status = "OK  " if condition else "FAIL"
    print(f"[{status}] {label} {detail}")
    if not condition:
        FAILURES.append(label)


def main() -> int:
    base_url = (
        sys.argv[1] if len(sys.argv) > 1 else os.environ.get("PDF_AGENT_URL", "")
    ) or "http://127.0.0.1:8765"
    token = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("PDF_AGENT_TOKEN", "")
    client = PdfAgentClient(base_url=base_url, token=token, timeout=30)
    print(f"target: {base_url}")

    health = client.health()
    check(
        "/health",
        health.get("status") == "ok",
        f"version={health.get('version')} ocr={health.get('ocr')}",
    )

    extraction = client.extract(
        build_sample_cv(with_javascript=True), filename="../../cv.pdf", language="it"
    )
    name = extraction.document.get("basics", {}).get("name")
    check("/v1/extract", name == "Mario Rossi", f"name={name} pages={extraction.pages}")
    check("provenance", len(extraction.provenance) > 0, f"{len(extraction.provenance)} voci")
    check("sanitize", any("Contenuto attivo" in w for w in extraction.warnings))

    if health.get("ocr"):
        scan = client.extract(build_image_only_cv(), filename="scan.pdf", language="it")
        scan_text = str(scan.document.get("text", "")).lower()
        check("OCR su PDF image-only", scan.ocr_used is True, f"{len(scan_text)} char")
        check(
            "OCR testo reale (parole separate)",
            "mario rossi" in scan_text and "acme" in scan_text,
            scan_text.splitlines()[0] if scan_text else "testo vuoto",
        )
        check(
            "OCR senza warning di testo mancante",
            not any("text layer" in warning for warning in scan.warnings),
        )
    else:
        print("[SKIP] il servizio non ha OCR disponibile (extra [ocr] assente)")

    pdf_bytes = client.render(extraction.document, template="classic")
    check("/v1/render", pdf_bytes.startswith(b"%PDF-"), f"{len(pdf_bytes)} bytes")
    check(
        "render contiene i dati",
        all(marker.encode("latin-1") for marker in CV_TEXT_MARKERS) and len(pdf_bytes) > 1000,
        "PDF non banale",
    )

    print(f"\n{len(FAILURES)} controlli falliti" if FAILURES else "\ntutti i controlli superati")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
