"""OCR tests: the line rebuild always, the image-only extraction when installed."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pdf_builder import build_image_only_cv

from app.config import get_settings
from app.main import app
from app.ocr import _lines, ocr_available


def test_boxes_are_rebuilt_into_reading_order() -> None:
    # Two boxes on the same baseline must be joined with a space, in x order.
    boxes = [
        (100.2, 210.0, 11.0, "Rossi"),
        (100.0, 56.0, 11.0, "Mario"),
        (140.0, 56.0, 11.0, "Engineer"),
    ]

    assert _lines(boxes) == ["Mario Rossi", "Engineer"]
    assert _lines([]) == []


def test_image_only_pdf_is_read_by_ocr(monkeypatch) -> None:
    """The whole point of the OCR branch: a scan yields text, not a warning."""
    if not ocr_available():
        pytest.skip("extra [ocr] non installato: pip install -e '.[ocr]'")

    monkeypatch.setenv("PDF_AGENT_OCR_ENABLED", "1")
    get_settings.cache_clear()
    client = TestClient(app)

    response = client.post(
        "/v1/extract",
        files={"file": ("scan.pdf", build_image_only_cv(), "application/pdf")},
        data={"language": "it"},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ocr_used"] is True
    assert not any("text layer" in warning for warning in payload["warnings"]), payload["warnings"]

    document = payload["document"]
    text = document["text"].lower()
    # The fixture really says "Mario Rossi": both words, with the space intact.
    assert "mario rossi" in text
    assert "acme" in text
    assert document["basics"]["name"] == "Mario Rossi"
    assert document["work"], "l'OCR non è passato dal parser delle sezioni"
    assert document["work"][0]["start"] == "2021"
