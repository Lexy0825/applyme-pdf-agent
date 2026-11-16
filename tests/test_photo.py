"""Profile photo: padded square crop and safe fallback when no face exists."""

from __future__ import annotations

from pdf_builder import build_sample_cv

from app.photo import extract_profile_photo, face_crop_box


def test_face_crop_centres_and_adds_offset() -> None:
    box = face_crop_box((100, 100, 50, 40), (400, 400), offset=0.35)

    assert box == (82, 78, 167, 163)


def test_face_crop_clamps_at_the_page_edge() -> None:
    box = face_crop_box((0, 0, 50, 50), (200, 200), offset=0.5)

    assert box == (0, 0, 100, 100)


def test_face_crop_rejects_empty_face() -> None:
    assert face_crop_box((10, 10, 0, 0), (200, 200)) is None


def test_text_only_cv_has_no_photo() -> None:
    assert extract_profile_photo(build_sample_cv()) is None
