"""Tests for the PDF Agent service (contract, guards, privacy, rendering)."""

from __future__ import annotations

from io import BytesIO

import pdfplumber
import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient
from pdf_builder import CV_TEXT_MARKERS, build_pdf, build_sample_cv

from app.config import get_settings
from app.main import app
from app.ocr import ocr_available
from app.sanitize import sanitize_pdf

TOKEN = "s3cret-token"


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture()
def secured_client(monkeypatch) -> TestClient:
    monkeypatch.setenv("PDF_AGENT_TOKEN", TOKEN)
    get_settings.cache_clear()
    return TestClient(app)


def _post_cv(client: TestClient, data: bytes, *, token: str | None = None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.post(
        "/v1/extract",
        files={"file": ("cv.pdf", data, "application/pdf")},
        data={"language": "it"},
        headers=headers,
    )


def test_health_reports_version_and_ocr_flag(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["version"] == "0.1.0"
    # Reflects the environment: True when the optional [ocr] extra is installed.
    assert payload["ocr"] is ocr_available()


def test_extract_requires_token_when_configured(secured_client: TestClient) -> None:
    response = _post_cv(secured_client, build_sample_cv())

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_extract_accepts_valid_token(secured_client: TestClient) -> None:
    response = _post_cv(secured_client, build_sample_cv(), token=TOKEN)

    assert response.status_code == 200, response.text


def test_extract_returns_normalised_cv(client: TestClient) -> None:
    response = _post_cv(client, build_sample_cv())

    assert response.status_code == 200, response.text
    payload = response.json()
    document = payload["document"]

    assert payload["pages"] == 2
    assert payload["ocr_used"] is False
    assert document["basics"]["name"] == "Mario Rossi"
    assert document["basics"]["headline"] == "Backend Engineer"
    assert document["basics"]["email"] == "mario.rossi@example.com"
    assert document["basics"]["phone"].startswith("+39")
    assert "linkedin.com/in/mariorossi" in document["basics"]["links"]
    assert "6 anni di esperienza" in document["summary"]

    assert len(document["work"]) == 2
    first, second = document["work"]
    assert first["role"] == "Senior Backend Engineer"
    assert first["company"] == "Acme Srl"
    assert first["start"] == "2021"
    assert first["end"] == "present"
    assert len(first["highlights"]) == 2
    assert second["role"] == "Junior Developer"
    assert second["company"] == "Studio Bianchi"

    assert len(document["education"]) == 1
    assert document["education"][0]["degree"].startswith("Laurea Magistrale")
    assert document["education"][0]["institution"] == "Universita di Milano"

    assert document["skills"][0]["label"] == "Linguaggi"
    assert "Python" in document["skills"][0]["keywords"]
    assert document["languages"][0] == {"language": "Italiano", "level": "madrelingua"}
    assert any(section["title"] == "PROGETTI" for section in document["sections"])

    # Every extracted value says where it came from.
    assert payload["provenance"], "provenance vuota"
    assert all(item["reference"].startswith("p.") for item in payload["provenance"])
    assert document["text"].startswith("Mario Rossi")


def test_extract_rejects_non_pdf(client: TestClient) -> None:
    response = _post_cv(client, b"non sono un pdf" * 20)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "validation_error"


def test_extract_rejects_file_over_limit(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("PDF_AGENT_MAX_BYTES", "64")
    get_settings.cache_clear()

    response = _post_cv(client, build_sample_cv())

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_extract_rejects_too_many_pages(client: TestClient, monkeypatch) -> None:
    monkeypatch.setenv("PDF_AGENT_MAX_PAGES", "1")
    get_settings.cache_clear()

    response = _post_cv(client, build_sample_cv())

    assert response.status_code == 413
    assert "page" in response.json()["error"]["message"].lower()


def test_sanitize_strips_active_content(client: TestClient) -> None:
    sanitized = sanitize_pdf(build_sample_cv(with_javascript=True), settings=get_settings())

    assert "/OpenAction" in sanitized.removed
    assert sanitized.data.startswith(b"%PDF-")
    assert sanitized.warnings

    response = _post_cv(client, build_sample_cv(with_javascript=True))
    assert response.status_code == 200
    assert any("Contenuto attivo rimosso" in item for item in response.json()["warnings"])


def test_extract_flags_page_without_text_layer(client: TestClient) -> None:
    response = _post_cv(client, build_pdf([[]]))

    assert response.status_code == 200
    payload = response.json()
    assert payload["ocr_used"] is False
    assert payload["document"]["basics"]["name"] is None
    assert any("text layer" in item for item in payload["warnings"])


def test_photo_endpoint_returns_null_without_face(client: TestClient) -> None:
    response = client.post(
        "/v1/photo", files={"file": ("cv.pdf", build_sample_cv(), "application/pdf")}
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"photo": None}


def test_render_returns_readable_pdf(client: TestClient) -> None:
    document = _post_cv(client, build_sample_cv()).json()["document"]

    response = client.post("/v1/render", json={"content": document, "template": "classic"})

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    pdf_bytes = response.content
    assert pdf_bytes.startswith(b"%PDF-")

    rendered = pdfium.PdfDocument(pdf_bytes)
    try:
        assert len(rendered) >= 1
    finally:
        rendered.close()

    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    for marker in CV_TEXT_MARKERS:
        assert marker in text


def test_render_rejects_unknown_template(client: TestClient) -> None:
    response = client.post(
        "/v1/render", json={"content": {"basics": {"name": "Mario Rossi"}}, "template": "nope"}
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "validation_error"


def test_render_rejects_empty_content(client: TestClient) -> None:
    response = client.post("/v1/render", json={"content": {}, "template": "classic"})

    assert response.status_code == 400
    assert "empty" in response.json()["error"]["message"].lower()


def test_logs_never_contain_cv_text(client: TestClient, caplog) -> None:
    caplog.set_level("INFO", logger="pdfagent")

    _post_cv(client, build_sample_cv())

    logged = caplog.text
    assert "extract_ok" in logged, "il service non ha loggato l'estrazione"
    for secret in ("Mario Rossi", "mario.rossi@example.com", "+39 333 1234567"):
        assert secret not in logged
