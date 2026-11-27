"""The renderer must honour the template and embed the profile photo."""

from __future__ import annotations

import base64
import io

import pdfplumber
import pikepdf
import pytest
from PIL import Image

from app.errors import ApiError
from app.render import _build_html, _css, render_pdf


def _photo() -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (240, 240), (31, 107, 79)).save(buffer, format="JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def _cv(*, photo: bool = True) -> dict:
    content: dict = {
        "basics": {
            "name": "Marco Bellini",
            "headline": "Senior Backend Engineer",
            "email": "marco.bellini@example.com",
            "phone": "+39 02 1234567",
            "location": "Milano",
            "links": ["https://example.com/marco"],
        },
        "summary": "Sette anni di backend Python, API e dati.",
        "work": [
            {
                "role": "Senior Backend Engineer",
                "company": "Northwind",
                "start": "2021",
                "end": "Presente",
                "highlights": ["Ridotto la latenza delle API del 40%.", "Guidato 4 sviluppatori."],
            }
        ],
        "education": [
            {
                "degree": "Ingegneria Informatica",
                "institution": "Politecnico di Milano",
                "end": "2019",
            }
        ],
        "skills": [{"label": "Backend", "keywords": ["Python", "FastAPI", "PostgreSQL"]}],
        "languages": [{"language": "Italiano", "level": "Madrelingua"}],
    }
    if photo:
        content["basics"]["photo"] = _photo()
    return content


def _text(pdf: bytes) -> str:
    with pdfplumber.open(io.BytesIO(pdf)) as document:
        return "\n".join((page.extract_text() or "") for page in document.pages)


def _pages(pdf: bytes) -> int:
    with pdfplumber.open(io.BytesIO(pdf)) as document:
        return len(document.pages)


def _images(pdf: bytes) -> int:
    found = 0
    with pikepdf.open(io.BytesIO(pdf)) as document:
        for page in document.pages:
            for obj in page.resources.get("/XObject", {}).values():
                if obj.get("/Subtype") == "/Image":
                    found += 1
    return found


def test_modern_embeds_the_photo_and_stays_short():
    pdf = render_pdf(_cv(), "modern")
    assert pdf.startswith(b"%PDF-")
    assert "Marco Bellini" in _text(pdf)
    assert _images(pdf) >= 1
    assert 1 <= _pages(pdf) <= 2


def test_classic_differs_from_modern():
    classic = render_pdf(_cv(), "classic")
    modern = render_pdf(_cv(), "modern")
    assert classic != modern
    assert "Marco Bellini" in _text(classic)
    assert "Marco Bellini" in _text(modern)


def test_modern_css_uses_the_accent_colour():
    assert "#1F6B4F" in _css("modern")
    assert "#1F6B4F" not in _css("classic")


def test_photo_missing_still_renders():
    pdf = render_pdf(_cv(photo=False), "modern")
    assert "Marco Bellini" in _text(pdf)
    assert _images(pdf) == 0


def test_malformed_photo_is_ignored():
    content = _cv(photo=False)
    content["basics"]["photo"] = "data:image/jpeg;base64,not-base64!!"
    pdf = render_pdf(content, "modern")
    assert "Marco Bellini" in _text(pdf)


def test_compact_is_an_alias_of_classic():
    assert _css("compact") == _css("classic")
    assert render_pdf(_cv(photo=False), "compact").startswith(b"%PDF-")


def test_unknown_template_is_rejected():
    with pytest.raises(ApiError):
        render_pdf(_cv(), "fancy")


def test_modern_markup_puts_the_photo_in_a_header_table():
    content = _cv()
    markup = _build_html(content, "modern", content["basics"]["photo"])
    assert 'class="head"' in markup
    assert 'src="data:image/jpeg;base64,' in markup
    assert "border-left" in markup
